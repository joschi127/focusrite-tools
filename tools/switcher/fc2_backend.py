"""Focusrite Control 2 backend of the Focusrite Switcher: connect (with waiting), apply a profile, dry run.

Uses `tools/lib/fc2_client.py`. Profiles are maps of role path -> value, see `switcher_config.fc2_profile()`.
Pairing: `fc2_pairing.py`.
"""

import os
import time

from fc2_client import Fc2Client, Fc2Error, Fc2Identity, Fc2NotPairedError, VALUE_METHODS, find_server

RETRY_INTERVAL_SECONDS = 3.0
DISCOVERY_TIMEOUT_SECONDS = 5.0
GAIN_TOLERANCE = 0.05


class PairingRequired(Exception):
    """The switcher's identity file is missing or Focusrite Control 2 does not know its public key."""


def pairing_hint(identity_path):
    return ("Run 'focusrite_switcher.exe pair' (or 'python focusrite_switcher.py pair') once as administrator while "
            "Focusrite Control 2 is open and approve the request there. Identity file: {}".format(identity_path))


def load_identity(identity_path):
    """Load the switcher's key pair. Never creates one: that is done by pairing, see pair()."""
    if not os.path.exists(identity_path):
        raise PairingRequired("The Focusrite Control 2 identity file does not exist, this computer is not paired "
                              "yet. " + pairing_hint(identity_path))
    try:
        return Fc2Identity.load(identity_path)
    except (OSError, ValueError, KeyError) as e:
        raise Fc2Error("Reading the identity file {} failed: {}".format(identity_path, e))


def _finder(identity):
    """Default discovery: direct by host with the server data stored in the identity file, else mDNS."""
    return lambda timeout, host: find_server(host, identity, timeout)


def wait_for_server(host, wait_seconds, log=print, discover_fn=None, sleep=time.sleep, clock=time.monotonic,
                    identity=None):
    """Find FC2 (directly by ``host`` if known, else mDNS), retrying until ``wait_seconds`` elapse."""
    discover_fn = discover_fn or _finder(identity)
    return _retry(lambda: discover_fn(timeout=DISCOVERY_TIMEOUT_SECONDS, host=host), wait_seconds, log, sleep, clock)


def connect(identity, host, wait_seconds, log=print, discover_fn=None, client_factory=Fc2Client,
            sleep=time.sleep, clock=time.monotonic, identity_path=""):
    """Discover FC2 and open a secure session, retrying until ``wait_seconds`` elapse.

    FC2 only runs while its app is open in the user session; at logon it may still be starting. HTTP 404 (client not
    paired) is not retried but raised as PairingRequired.
    """
    discover_fn = discover_fn or _finder(identity)

    def attempt():
        server = discover_fn(timeout=DISCOVERY_TIMEOUT_SECONDS, host=host)
        client = client_factory(server, identity)
        try:
            client.connect()
        except Fc2NotPairedError:
            client.close()
            raise PairingRequired("Focusrite Control 2 at {} does not know this client (HTTP 404). {}".format(
                server.host, pairing_hint(identity_path)))
        except BaseException:
            client.close()
            raise
        log(" -> Connected to Focusrite Control 2 at {}.".format(server.host))
        return client

    return _retry(attempt, wait_seconds, log, sleep, clock)


def _retry(function, wait_seconds, log, sleep, clock):
    deadline = clock() + wait_seconds
    attempt = 0
    while True:
        attempt += 1
        try:
            return function()
        except (Fc2Error, OSError) as e:
            remaining = deadline - clock()
            if remaining <= 0:
                raise Fc2Error("Focusrite Control 2 not reachable (waited {:g} s, {} attempts): {}".format(
                    wait_seconds, attempt, e))
            log(" -> Attempt {}: {} - retrying for {:.0f} more seconds ...".format(attempt, e, remaining))
            sleep(min(RETRY_INTERVAL_SECONDS, remaining))


#
# Profiles
#

def values_match(class_name, current, target, position_names=None):
    """Compare a value read from FC2 with the profile value (switch by name or number, gains with tolerance)."""
    if class_name == "OcaSwitch":
        if isinstance(target, str) and not target.isdigit():
            return position_names is not None and 0 <= current < len(position_names) \
                and position_names[current] == target
        return current == int(target)
    if isinstance(current, bool) or isinstance(target, bool):
        return bool(current) == bool(target)
    if isinstance(current, (int, float)) and isinstance(target, (int, float)):
        return abs(float(current) - float(target)) <= GAIN_TOLERANCE
    return current == target


def format_value(class_name, value, position_names=None):
    if class_name == "OcaSwitch" and isinstance(value, int) and position_names and 0 <= value < len(position_names):
        return "{} ({})".format(position_names[value], value)
    if isinstance(value, float):
        return "{:.3f}".format(value).rstrip("0").rstrip(".")
    return str(value)


def plan(client, profile):
    """Resolve and validate every path of ``profile`` and read the current values (one round trip for the values).

    Returns a list of dicts (path, class_name, current, target, position_names, matches). Raises Fc2Error for unknown
    paths, read-only objects and unknown switch positions - before anything is written.
    """
    entries = []
    for path, target in profile.items():
        obj = client.resolve(path)
        methods = VALUE_METHODS.get(obj.class_name)
        if not methods or methods[2] is None:
            raise Fc2Error("{} ({}) is not writable.".format(path, obj.class_name))
        names = client.position_names(path) if obj.class_name == "OcaSwitch" else None
        if names is not None and isinstance(target, str) and not target.isdigit() and target not in names:
            raise Fc2Error("Unknown position '{}' for {}, valid: {}".format(target, path, names))
        entries.append({"path": path, "class_name": obj.class_name, "target": target, "position_names": names})
    current = client.get_many([e["path"] for e in entries])
    for entry in entries:
        entry["current"] = current[entry["path"]]
        entry["matches"] = values_match(entry["class_name"], entry["current"], entry["target"],
                                        entry["position_names"])
    return entries


def describe_plan(entries):
    lines = []
    for e in entries:
        lines.append("    {}: {} -> {}{}".format(
            e["path"], format_value(e["class_name"], e["current"], e["position_names"]), e["target"],
            "" if e["matches"] else "  (change)"))
    return lines


def nudge_value(entry):
    """A value close to the target but different from it (see apply_profile ``force``)."""
    target, class_name = entry["target"], entry["class_name"]
    if class_name == "OcaSwitch":
        names = entry["position_names"] or []
        index = names.index(target) if isinstance(target, str) and target in names else int(target)
        return 1 if index == 0 else 0
    if isinstance(target, bool):
        return not target
    if isinstance(target, (int, float)):
        if class_name == "OcaPanBalance":
            return float(target) - 0.1 if float(target) > 0 else float(target) + 0.1
        return float(target) - 1.0 if float(target) > -127 else float(target) + 1.0
    return None


def apply_profile(client, profile, log=print, force=True):
    """Validate, set all values, read them back. Returns the list of mismatch descriptions.

    ``force``: first write a value close to the target, then the target. FC2 only sends values to the interface that
    differ from the state it believes the device has; with the Scarlett 2nd Gen that state can be stale (it does not
    read the mixer back from the hardware), e.g. after a switch while FC2 was quitting at logoff. Then a plain write of
    the "unchanged" target does nothing (seen on audioboy 2026-12-25: FC2 reported 'computer', the interface still
    passed the inputs through). The intermediate value lasts only one round trip (some milliseconds).
    """
    entries = plan(client, profile)
    changes = sum(1 for e in entries if not e["matches"])
    log(" -> {} values, {} differ from the profile. Setting all of them{} ...".format(
        len(entries), changes, " (forced)" if force else ""))
    if force:
        nudges = {e["path"]: nudge_value(e) for e in entries}
        client.set_many({path: value for path, value in nudges.items() if value is not None})
    client.set_many(profile)
    after = client.get_many(list(profile))
    mismatches = []
    for e in entries:
        value = after[e["path"]]
        if not values_match(e["class_name"], value, e["target"], e["position_names"]):
            mismatches.append("{}: expected {}, read back {}".format(
                e["path"], e["target"], format_value(e["class_name"], value, e["position_names"])))
    return mismatches
