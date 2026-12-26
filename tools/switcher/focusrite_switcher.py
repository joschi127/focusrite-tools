"""Focusrite Switcher: switch a Scarlett between the profiles `computer` and `standalone` (or any configured one).

Backends (config.yml `backend`):
    legacy  Focusrite Control 3.x (Focusrite Control Server, XML API), profiles in section `profiles`
    fc2     Focusrite Control 2 (AES70), profiles in section `profiles_fc2`, pair once with `pair`

Usage:
    focusrite_switcher.py [profile] [--dry-run]     CHANGES the device (default profile: computer)
    focusrite_switcher.py pair [--qr <hex>]         fc2 only: pair with Focusrite Control 2 (creates the identity file)

Options: --config <config.yml>, --backend legacy|fc2, --identity <file>, --host <ipv4>. `--dry-run` (or environment
variable DRY_RUN=1) prints what would be set and changes nothing (fc2: connects, validates all paths and reads the
current values; legacy: only lists the commands).
"""

import argparse
import re
import sys
import os
import time

import yaml

# Shared modules (focusrite_client, client_identity, fc2_client) live in tools/lib. When frozen by PyInstaller they are
# bundled into the exe (tools/installer_windows passes --paths tools/lib), so the path insert only matters when run as a script.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from focusrite_client import (FocusriteClient, FocusriteClientError, default_client_name,  # noqa: E402
                              find_active_server_port, generate_client_key, parse_device_id)
from switcher_config import (ConfigError, fc2_profile, fc2_settings, get_backend, legacy_profile,  # noqa: E402
                             load_config)

try:
    import win32gui
    import win32con
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
CONFIG_FILE_PATH = os.path.join(APP_DIR, "config.yml")
DEFAULT_CONFIG_FILE_PATH = os.path.join(APP_DIR, "config.default.yml")
LOG_FILE_PATH = os.path.join(APP_DIR, "error.log")
# Activity log (every switch, success or failure). On Windows in %ProgramData%\focusrite-tools, which the installer
# creates writable for users: the logon task runs as the user, the shutdown task as SYSTEM, and the program folder is
# not writable for users. Elsewhere (or if that folder does not exist) next to the script.
ACTIVITY_LOG_DIR = os.path.join(os.environ.get("ProgramData", ""), "focusrite-tools")
if not (os.name == "nt" and os.path.isdir(ACTIVITY_LOG_DIR)):
    ACTIVITY_LOG_DIR = APP_DIR
ACTIVITY_LOG_PATH = os.path.join(ACTIVITY_LOG_DIR, "switcher.log")
ACTIVITY_LOG_MAX_BYTES = 512 * 1024


def write_activity(level, message):
    """Append one line to switcher.log (rotated to switcher.log.1 at 512 KB). Never raises."""
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    user = os.environ.get("USERNAME") or os.environ.get("USER") or "?"
    try:
        if os.path.exists(ACTIVITY_LOG_PATH) and os.path.getsize(ACTIVITY_LOG_PATH) > ACTIVITY_LOG_MAX_BYTES:
            os.replace(ACTIVITY_LOG_PATH, ACTIVITY_LOG_PATH + ".1")
        with open(ACTIVITY_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {level} ({user}): {message}\n")
    except Exception:
        pass


def write_log(level, message):
    """Errors and warnings: error.log next to the program and the activity log."""
    write_activity(level, message)
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_FILE_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {level}: {message}\n")
    except Exception:
        pass


def show_warning(message):
    """Logs a warning to the console and shows a message box if on Windows."""
    print(f" -> WARNING: {message}")
    if HAS_WIN32:
        win32gui.MessageBox(0, message, "Focusrite Switcher Warning", win32con.MB_ICONWARNING | win32con.MB_OK)


def log_error_and_exit(message):
    write_log("ERROR", message)
    if HAS_WIN32:
        win32gui.MessageBox(0, message, "Focusrite Switcher Error", win32con.MB_ICONERROR | win32con.MB_OK)
    else:
        print(f"UI NOTIFICATION (Simulated): {message}")
    sys.exit(1)


def save_config(config, config_path):
    """Saves the current configuration to the YAML file."""
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.dump(config, f, default_flow_style=False, sort_keys=False)
    except Exception:
        pass


def ensure_client_key(config, loaded_config, config_path):
    """Return a stable client key, generating and persisting a random 8-digit one if not set yet.

    The client key identifies this client to the Focusrite Control Server and the user's approval is
    bound to it, so it must stay stable. If the configured value is still null (~), a random 8-digit
    key is generated once and written back to config.yml.
    """
    client_key = config["network"].get("client_key")
    if client_key:
        return str(client_key)

    client_key = generate_client_key()
    config["network"]["client_key"] = client_key

    # Persist into config.yml without filling in the other defaults.
    if not isinstance(loaded_config.get("network"), dict):
        loaded_config["network"] = {}
    loaded_config["network"]["client_key"] = client_key
    save_config(loaded_config, config_path)

    return client_key


def client_name(config):
    """Name shown in Focusrite Control / FC2; null (~) in config means "focusrite-tools-<computer name>"."""
    return config["network"].get("client_name") or default_client_name()


#
# Legacy backend (Focusrite Control 3.x)
#

def execute_commands(host, port, command_list, client_key, name):
    """Opens a single connection and runs the full protocol: handshake, device-subscribe, then the commands.

    All low-level server communication (correct length-prefix framing, handshake with `client-key`, the
    mandatory `<device-subscribe .. subscribe="true"/>` step and the receive loop) is handled by
    `FocusriteClient` in `tools/lib/focusrite_client.py`.
    """
    try:
        with FocusriteClient(host, port, client_key=client_key, timeout=5.0, hostname=name) as client:
            # 1. Handshake. The response carries the approval state; while authorised="false" the server
            #    silently ignores every <set> until the client is trusted in the Focusrite Control app.
            #    It also carries the device-arrival element with the actual device id.
            handshake_response = client.handshake()
            if b'authorised="false"' in handshake_response:
                show_warning(
                    f"This client ({name}) is not approved yet (authorised=\"false\"). The Focusrite Control "
                    "Server will ignore all commands until you approve this client in the Focusrite Control "
                    "desktop application.")
                sys.exit(1)

            # 2. Determine the actual device id from the device-arrival response so that the subscribe
            #    and <set> commands target the right device even when the server assigns an id != "1".
            devid = parse_device_id(handshake_response)
            print(f" -> Device id from server: {devid}")

            # 3. Subscribe to the device. REQUIRED before the server accepts any <set> command.
            client.subscribe(devid=devid)

            # 4. Send the actual commands. Replace any hardcoded devid in the command strings with the
            #    id received from the server, then send them. We do NOT read after each one - reading
            #    mid-stream interrupts the server's reconfiguration (this is what made routing-profile
            #    switches like "System Playback" fail).
            for cmd in command_list:
                if not cmd:
                    continue

                # Substitute the placeholder devid ("1") in the command with the actual server devid.
                cmd = re.sub(r'{{devid}}', f'{devid}', cmd)
                print(f"Sending command: {cmd}")
                client.send_command(cmd)

            # 5. Read the server response ONCE after all commands have been sent, exactly like the standalone
            #    test script does. A connection reset here is an expected side effect of a routing-profile
            #    change, so we tolerate it instead of failing.
            try:
                state = client.receive()
                if state:
                    print(f" -> Commands sent; received {len(state)} bytes of device state.")
                    print(f" -> State dump:\n{state.decode('utf-8', errors='ignore')}")
                else:
                    print(" -> Commands sent (no state dump returned by the server).")
            except FocusriteClientError:
                print(" -> Commands sent; the server reset the connection while reconfiguring (expected).")

    except (FocusriteClientError, Exception) as e:
        log_error_and_exit(f"Failed to transmit data to server on port {port}. Error: {str(e)}")


def switch_to_profile_legacy(config, loaded_config, config_path, profile_name, dry_run=False):
    try:
        commands = legacy_profile(config, profile_name)
    except ConfigError as e:
        log_error_and_exit(str(e))
    if dry_run:
        print(f"DRY RUN (legacy): profile '{profile_name}' would send:")
        for cmd in commands:
            print(f"    {cmd}")
        return 0

    network = config["network"]
    host = network["host"]
    port_start, port_end = network["port_range"]
    client_key = ensure_client_key(config, loaded_config, config_path)

    port = find_active_server_port(host, port_start, port_end, network["timeout"], network.get("last_successful_port"))
    if not port:
        log_error_and_exit("Could not detect an active Focusrite Control Server instance.")

    # Save port to config if it's new
    if port != network.get("last_successful_port"):
        network["last_successful_port"] = port

        # Also update loaded_config to persist it without filling in defaults
        if not isinstance(loaded_config.get("network"), dict):
            loaded_config["network"] = {}
        loaded_config["network"]["last_successful_port"] = port
        save_config(loaded_config, config_path)

    print(f"Switching to profile: {profile_name}...")
    execute_commands(host, port, commands, client_key, client_name(config))
    write_activity("INFO", f"Profile '{profile_name}' sent (legacy, port {port}).")
    return 0


#
# Focusrite Control 2 backend (imported lazily, so the legacy backend works without PyNaCl, websockets, zeroconf)
#

def fc2_not_paired(message):
    """Clear message that pairing is needed (message box on Windows), logged to error.log; exit code 1."""
    write_log("WARNING", message)
    show_warning(message)
    sys.exit(1)


def switch_to_profile_fc2(config, config_dir, profile_name, dry_run=False, identity_override=None,
                          host_override=None):
    try:
        profile = fc2_profile(config, profile_name)
        identity_path, host, wait_seconds = fc2_settings(config, config_dir, identity_override, host_override)
    except ConfigError as e:
        log_error_and_exit(str(e))

    import fc2_backend
    from fc2_client import Fc2Error

    started = time.monotonic()

    try:
        identity = fc2_backend.load_identity(identity_path)
        print(f"Connecting to Focusrite Control 2 (host: {host or 'any, mDNS'}, waiting up to {wait_seconds:g} s)...")
        client = fc2_backend.connect(identity, host, wait_seconds, identity_path=identity_path)  # already connected
        try:
            if dry_run:
                entries = fc2_backend.plan(client, profile)
                changes = sum(1 for e in entries if not e["matches"])
                print(f"DRY RUN (fc2): profile '{profile_name}', {len(entries)} values, {changes} would change "
                      "(current -> profile):")
                print("\n".join(fc2_backend.describe_plan(entries)))
                return 0
            print(f"Switching to profile: {profile_name}...")
            mismatches = fc2_backend.apply_profile(client, profile)
        finally:
            client.close()
    except fc2_backend.PairingRequired as e:
        fc2_not_paired(str(e))
    except Fc2Error as e:
        log_error_and_exit(f"Focusrite Switcher (fc2): {e}")

    if mismatches:
        message = f"Profile '{profile_name}': {len(mismatches)} values differ after setting: " + "; ".join(mismatches)
        print(f" -> WARNING: {message}")
        write_log("WARNING", message)
        return 2
    print(f" -> Profile '{profile_name}' set and verified.")
    write_activity("INFO", f"Profile '{profile_name}' set and verified (fc2, {len(profile)} values, "
                           f"{time.monotonic() - started:.1f} s).")
    return 0


def pair_fc2(config, config_dir, qr_hex=None, identity_override=None, host_override=None):
    try:
        identity_path, host, wait_seconds = fc2_settings(config, config_dir, identity_override, host_override)
    except ConfigError as e:
        print(f"ERROR: {e}")
        return 1

    import fc2_pairing
    from fc2_client import Fc2Error

    try:
        fc2_pairing.pair(identity_path, client_name(config), host, wait_seconds, qr_hex=qr_hex)
    except (Fc2Error, OSError, EOFError) as e:
        print(f"ERROR: Pairing failed: {e}")
        write_log("ERROR", f"Pairing failed: {e}")
        return 1
    return 0


#
# Command line
#

def env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Switch Focusrite Scarlett routing profiles.")
    parser.add_argument("profile", nargs="?", default="computer",
                        help="profile name (default: computer), 'pair' to pair with Focusrite Control 2, or 'shutdown' to "
                             "switch to 'standalone', wait and shut Windows down")
    parser.add_argument("--dry-run", action="store_true", default=env_flag("DRY_RUN"),
                        help="print what would be set, change nothing (also: DRY_RUN=1)")
    parser.add_argument("--config", default=CONFIG_FILE_PATH, help="config.yml (default: next to the script/exe)")
    parser.add_argument("--backend", help="override the configured backend (legacy or fc2)")
    parser.add_argument("--identity", help="fc2: identity file (default: fc2.identity_file or fc2_identity.json "
                                           "next to config.yml)")
    parser.add_argument("--host", help="fc2: IPv4 address of the computer running Focusrite Control 2")
    parser.add_argument("--qr", help="pair: hex content of the QR code shown by Focusrite Control 2")
    return parser.parse_args(argv)


def shutdown_with_standalone(config, loaded_config, config_path, config_dir, backend, args):
    """Shortcut "Shut Down (Standalone Mode)": switch to 'standalone' while everything still runs normally, wait a few
    seconds so Focusrite Control sends the values to the interface, then shut Windows down.

    Needed because at power-off Windows removes the Scarlett about 1 s after the shutdown starts, and Focusrite
    Control 2 does not always get the values to the device in that time (audioboy 2026-12-26: values confirmed by FC2,
    interface stayed silent). Shuts down in any case; a failed switch is logged (and shown as a message box).
    """
    delay = float((config.get("shutdown") or {}).get("delay_seconds", 3))
    write_activity("INFO", f"Shutdown shortcut: switching to 'standalone', then shutting down after {delay:g} s.")
    try:
        if backend == "fc2":
            switch_to_profile_fc2(config, config_dir, "standalone", False, args.identity, args.host)
        else:
            switch_to_profile_legacy(config, loaded_config, config_path, "standalone", False)
    except SystemExit:
        pass  # error already logged by the switch functions
    except Exception as e:
        write_log("ERROR", f"Shutdown shortcut: switching failed: {e}")
    time.sleep(delay)
    if args.dry_run:
        print("DRY RUN: would run 'shutdown /s /t 0' now.")
        return 0
    import subprocess
    subprocess.run(["shutdown", "/s", "/t", "0"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return 0


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    config_path = os.path.abspath(args.config)
    config_dir = os.path.dirname(config_path)
    try:
        config, loaded_config = load_config(DEFAULT_CONFIG_FILE_PATH, config_path)
        backend = get_backend(config, args.backend)
    except ConfigError as e:
        log_error_and_exit(str(e))

    if args.profile == "shutdown":
        return shutdown_with_standalone(config, loaded_config, config_path, config_dir, backend, args)
    if args.profile == "pair":
        if backend != "fc2":
            print("Note: pairing is only needed for the fc2 backend (config.yml: backend: fc2).")
        return pair_fc2(config, config_dir, args.qr, args.identity, args.host)
    if backend == "fc2":
        return switch_to_profile_fc2(config, config_dir, args.profile, args.dry_run, args.identity, args.host)
    return switch_to_profile_legacy(config, loaded_config, config_path, args.profile, args.dry_run)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        log_error_and_exit(f"An unexpected runtime exception occurred:\n{str(e)}")
