"""Inspect and control a Scarlett through Focusrite Control 2 (AES70) from the command line.

Commands (read-only unless noted):
    discover                     find FC2 via mDNS
    pair                         request approval in FC2 (changes FC2: adds this client after you approve)
    pair --qr <hex>              finish pairing with the content of the QR code FC2 shows
    tree [--values] [--out F]    list the object tree (role paths), optionally with current values
    get <path> [<path> ...]      read values, e.g. Mixes/0/Channels/0/Gain
    set <path> <value> [...]     CHANGES the device: set values (switch: position number or name, mute/bool: true/false)

Options: --host <ip or host name> (direct connection without mDNS once the server is known from an earlier
discovery, stored in the identity file; else picks the server found via mDNS), --identity <file> (key pair, default per user, see
fc2_client.default_identity_path()), --name <client name> (default focusrite-tools-<computer name>).

Example:
    python fc2_inspect.py get Outputs/1/RoutedSource Mixes/0/Channels/8/Gain
    python fc2_inspect.py set Outputs/7/RoutedSource "Mix A"
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from fc2_client import (Fc2Client, Fc2Error, Fc2Identity, VALUE_METHODS, default_client_name,  # noqa: E402
                        default_identity_path, discover, find_server, onboarding_state, request_approval, send_qr_data)


def parse_value(text):
    lowered = text.lower()
    if lowered in ("true", "on", "yes"):
        return True
    if lowered in ("false", "off", "no"):
        return False
    for convert in (int, float):
        try:
            return convert(text)
        except ValueError:
            pass
    return text  # e.g. a switch position name like "Mix A"


def format_value(value):
    return "{:.3f}".format(value).rstrip("0").rstrip(".") if isinstance(value, float) else repr(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Focusrite Control 2 inspector (AES70).")
    parser.add_argument("--host", help="IPv4 address of the computer running FC2")
    parser.add_argument("--identity", default=os.environ.get("FOCUSRITE_FC2_IDENTITY") or default_identity_path())
    parser.add_argument("--name", default=default_client_name(), help="client name shown in FC2")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("discover")
    pair = sub.add_parser("pair")
    pair.add_argument("--qr", help="hex content of the QR code shown by FC2")
    tree = sub.add_parser("tree")
    tree.add_argument("--values", action="store_true")
    tree.add_argument("--out")
    get = sub.add_parser("get")
    get.add_argument("paths", nargs="+")
    set_ = sub.add_parser("set")
    set_.add_argument("pairs", nargs="+", help="<path> <value> [<path> <value> ...]")
    args = parser.parse_args(argv)

    try:
        if args.command == "discover":
            server = discover(host=args.host)
            print("host={} onboarding_port={} secure_port={} public_key={}".format(
                server.host, server.onboarding_port, server.secure_port, server.public_key_hex))
            return 0

        identity = Fc2Identity.load_or_create(args.identity)
        server = find_server(args.host, identity)  # direct by --host if the server is known, else mDNS

        if args.command == "pair":
            if args.qr:
                print("QR:", send_qr_data(server, args.qr))
            else:
                print("Client '{}', onboarding state: {}".format(args.name, onboarding_state(server)))
                print("Approve the request in Focusrite Control 2 ...")
                print("Decision:", request_approval(server, identity, args.name))
                print("Now FC2 shows a QR code: run 'pair --qr <hex content>'.")
            return 0

        with Fc2Client(server, identity) as client:
            if args.command == "tree":
                objects = client.tree()
                values = {}
                if args.values:
                    readable = [o.path for o in objects if o.class_name in VALUE_METHODS]
                    values = client.get_many(readable)
                lines = []
                for obj in objects:
                    line = "{}  [{} ono={}]".format(obj.path, obj.class_name, obj.ono)
                    if obj.path in values:
                        line += " = " + format_value(values[obj.path])
                    lines.append(line)
                text = "\n".join(lines) + "\n"
                if args.out:
                    with open(args.out, "w", encoding="utf-8") as f:
                        f.write(text)
                    print("{} objects -> {}".format(len(objects), args.out))
                else:
                    sys.stdout.write(text)
            elif args.command == "get":
                for path, value in client.get_many(args.paths).items():
                    print("{} = {}".format(path, format_value(value)))
            elif args.command == "set":
                if len(args.pairs) % 2:
                    parser.error("set needs pairs of <path> <value>")
                values = {args.pairs[i]: parse_value(args.pairs[i + 1]) for i in range(0, len(args.pairs), 2)}
                client.set_many(values)
                for path, value in client.get_many(list(values)).items():
                    print("{} = {}".format(path, format_value(value)))
        return 0
    except Fc2Error as e:
        print("ERROR: {}".format(e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
