# Focusrite Tools

A collection of utilities for Focusrite Scarlett audio interfaces.

## Tools

### Focusrite Switcher
This tool automates the routing profile switching on the Focusrite Scarlett 18i8 (2nd Gen) audio interface to
seamlessly handle transitions between active PC usage and standalone operations.

- **Computer Playback Mode: (`computer`)**  Switches the Scarlett to the "System Playback" preset. This will not
    route any inputs to the monitor or headphone outputs and allows you to use your computer's audio software for
    mixing and playback.
- **Standalone Mode (Laptop Off/Disconnected) (`standalone`):** Switches the Scarlett to the "8 Channel Analogue"
    preset. This will route all 8 analogue inputs to the monitor and headphone outputs.

All profile changes are automatically persisted to the hardware at all times by the Focusrite Control Server —
there is no separate "save to hardware" step required.

#### Backends

The switcher talks either to the legacy Focusrite Control 3.x or to Focusrite Control 2. Choose the backend in
`config.yml` next to `focusrite_switcher.py` / the exe (only the keys you change; defaults in `config.default.yml`):

- `backend: legacy` (default, unchanged from 1.0.0): Focusrite Control Server, XML API. Profiles in `profiles` as XML
  `<set>` commands (routing presets).
- `backend: fc2`: Focusrite Control 2 (AES70, `tools/lib/fc2_client.py`). FC2 has no presets, so the profiles in
  `profiles_fc2` are maps of object role path -> value, set in one batch and read back to verify (mismatches go to
  `error.log`). The defaults mirror the legacy presets for the Scarlett 18i8 (2nd Gen):
  - `computer` ("System Playback"): outputs 1–6 (monitor, headphones 1 and 2) on Mix A, Mix A plays Playback 1/2 at
    0 dB, Analogue 1–8 at -128 dB (off).
  - `standalone` ("8 Channel Analogue"): outputs 1–6 on Mix A, Mix A plays Analogue 1–8 and Playback 1/2 at 0 dB.

Example `config.yml` for Focusrite Control 2:

    backend: fc2
    fc2:
        identity_file: null   # null = fc2_identity.json next to config.yml (the folder of the exe)
        host: null            # null = mDNS; IP or host name = direct (e.g. 127.0.0.1), see below
        wait_seconds: 60      # retry discovery and connection this long (FC2 may still be starting at logon)
    profiles_fc2:
        computer:             # replaces the default profile "computer" completely
            Outputs/1/RoutedSource: Mix A       # switch by position name (None, Mix A ... Mix E) or number
            Mixes/0/Channels/8/Gain: 0          # gain in dB, -128 = off
            Mixes/0/Channels/8/Mute: false      # true = muted

Object paths: `docs/focusrite_control_2_api/scarlett-18i8-2nd-gen-tree.txt`, or list them with
`tools/inspect/fc2_inspect.py tree`. FC2 only runs while its app is open in the user session (no service).

FC2 announces its ports and public key only via mDNS (it does not answer unicast queries). After pairing or any
successful mDNS discovery they are stored in the identity file (`server`). With `host` set (IP or host name, e.g.
`127.0.0.1` on the same computer or a fixed IP for remote use) the switcher then connects directly without mDNS;
if the stored secure port is closed (FC2 picked other ports after a restart) it falls back to mDNS. Using
`127.0.0.1` locally also avoids the Windows firewall prompt caused by the mDNS socket.

Writes are forced by default (`apply_profile(force=True)`): each value is first set to a nearby value, then to
the target. Focusrite Control 2 does not read the mixer of a Scarlett 2nd Gen back from the hardware and only sends
changes against the state it believes, which can be stale (e.g. after a switch while FC2 was quitting at logoff).

#### Pairing with Focusrite Control 2

With `backend: fc2` the switcher has to be paired once, with Focusrite Control 2 open:

        focusrite_switcher.exe pair              (or: python focusrite_switcher.py pair)

1. The switcher creates its key pair in `fc2_identity.json` (if missing) and sends an approval request with the
   client name `focusrite-tools-<computer name>`. Approve it in Focusrite Control 2.
2. Focusrite Control 2 then shows a QR code. If Pillow and zxing-cpp are installed (optional,
   `pip install pillow zxing-cpp`), the switcher reads it from a screenshot; otherwise it asks for the content (hex
   string; decode the QR code e.g. with a phone). The last step can be repeated with `pair --qr <hex>`.

The key pair is stored next to `config.yml` (the folder of the exe), not per user: the logon task runs as the user,
the shutdown task as SYSTEM, and both need the same identity. In `%ProgramFiles%` this means pairing needs an
administrator prompt and every local user can read the key pair. Without the identity file, or if Focusrite Control
2 answers HTTP 404 (not paired), the switcher logs a warning to `error.log`, shows a message box on Windows and exits
without creating a key pair.

#### Command line

        focusrite_switcher.py [profile] [--dry-run] [--config FILE] [--backend legacy|fc2] [--identity FILE] [--host IP]
        focusrite_switcher.py pair [--qr HEX]

`--dry-run` (or `DRY_RUN=1`) changes nothing: with `fc2` it connects, validates all paths and switch positions, reads
the current values and prints `current -> profile` per value; with `legacy` it only lists the commands.

Tested on Linux against Focusrite Control 2 1.1250 (Scarlett 18i8 2nd Gen, FC2 on another computer): dry run of both
default profiles, error paths (missing identity file, FC2 not reachable, unknown position, read-only object).
Verified on Windows (2026-12-25): writing profiles, pairing, the exe build, the scheduled tasks incl. a reboot test.
Not tested: reading the QR code from the screen (optional Pillow/zxing-cpp).

## Compatibility

The tools talk to the **Focusrite Control Server** (Windows service `Focusrite Control Server`, `ControlServer.exe`)
of the **legacy "Focusrite Control" 3.x** software (last version 3.27.0, offered on focusrite.com as "Legacy Focusrite
Control" download). They do **not** work with the successor **Focusrite Control 2** (versions 1.x):

- Focusrite Control 2 has no Control Server service and no XML API. Only the app itself listens (TCP 58322/58323,
  only while it is open) and speaks an authenticated AES70/OCA protocol over WebSocket (discovered via Bonjour
  `_ocaws._tcp`, pairing with key exchange and a QR code), used by the Focusrite Control 2 mobile app. The
  `<client-details>` handshake gets no response there.
- None of the projects using the old API (e.g. Focusrite-Midi-Control, the Companion modules) mention Focusrite
  Control 2; they require the Control Server as well. Unofficial projects for Focusrite Control 2 (AES70 or direct
  USB) exist, e.g.
  [alexanderdalesio/focusrite-control-2-api](https://github.com/alexanderdalesio/focusrite-control-2-api) and
  [brendlij/focusrite-control-service](https://github.com/brendlij/focusrite-control-service) (REST/MQTT), both
  tested with 4th Gen devices only. Focusrite Control 2 also offers built-in MIDI control (fixed CC/NRPN numbers).
- Focusrite supports the Scarlett 2nd Gen (6i6, 18i8, 18i20) in Focusrite Control 2 (initially as beta) and still
  offers "Legacy Focusrite Control" 3.27.0 on the device download pages. Both must not be installed at the same time.
- Do not start Focusrite Control 2 while the legacy software is in use: on start it offers to uninstall Focusrite
  Control and to reset the interface to default settings ("Let's get your device ready for Focusrite Control 2").
- Verified on 2026-12-25 with a Scarlett 18i8 (2nd Gen) on Windows 11: Focusrite Control 2 1.1250 → no response;
  after installing Focusrite Control 3.27.0 the server listened on TCP 49670 again and handshake, subscription,
  state dump and `<set>` (routing presets "8 Channel Analogue" and "System Playback", from another computer on the
  local network) worked unchanged; changes show up in the Focusrite Control UI immediately.
- The server listens on all interfaces (`0.0.0.0`), so clients on the local network work too, if the Windows firewall
  rule "Focusrite Control" (created by the installer, profiles Domain and Private) covers the network profile.

## Client Identity (Approval)

Every client has to be approved once in the Focusrite Control desktop application. All tools in this repository
identify themselves the same way:

- **Name** (shown in Focusrite Control): `focusrite-tools-<computer name>`, e.g. `focusrite-tools-audioboy`. The
  computer name is lowercased, reduced to `a-z` and `0-9` (no spaces, hyphens or other characters) and cut to 15
  characters. The switcher accepts an override in `config.yml` (`network.client_name`). The rule lives in
  `tools/lib/client_identity.py`.
- **Key** (`client-key`, the approval is bound to it): random 8 digits, generated on first use and stored by the
  tool. The switcher stores it in `config.yml` (`network.client_key`), `send_test` uses the environment variable
  `FOCUSRITE_CLIENT_KEY` or `tools/send_test/client_key.txt`. The key is never derived from the name, as anyone on
  the network could compute it and pose as an approved client. If the stored key is lost, a new one is generated
  and the client has to be approved again.
- **Focusrite Control 2** identifies a client by an X25519 key pair instead of the key (see "Pairing with Focusrite
  Control 2" above for the switcher; `fc2_inspect.py` stores its key pair per user).

---

## Project Structure

- `docs/` - Project documentation.
  - `focusrite_control_api/` - Documentation of the Focusrite Control Server XML API.
- `tools/` - Contains individual Focusrite utilities.
  - `lib/` - Modules shared by the tools.
    - `fc2_client.py` - Client for Focusrite Control 2 (AES70): discovery, pairing, read/write by role path.
    - `focusrite_client.py` - Client for the Focusrite Control Server (legacy Focusrite Control 3.x, XML API).
    - `client_identity.py` - Client name `focusrite-tools-<computer name>` and legacy client key.
  - `installer_windows/installer_windows.py` - Installer for all Windows components (GUI and command line).
  - `fc2_launcher/fc2_headless_launcher.py` - Starts Focusrite Control 2 without a visible window (logon).
  - `inspect/fc2_inspect.py` - Command line tool for Focusrite Control 2: `discover`, `pair`, `tree`, `get`, `set`.
  - `fc2_prototype/` - Node.js prototype the Python client was derived from.
  - `send_test/` - Tool for testing communication with Focusrite Control Server.
    - `focusrite_send_test.py` - Minimal script to send XML commands to the server.
  - `switcher/` - The Focusrite Switcher tool.
    - `focusrite_switcher.py` - Core automation script (command line, legacy backend).
    - `switcher_config.py`, `fc2_backend.py`, `fc2_pairing.py` - Configuration, Focusrite Control 2 backend, pairing.
    - `config.default.yml` - Default configuration and profiles.
- `requirements.txt` - Project dependencies.
- `tests/` - Hardware-free unit tests (`python -m unittest discover tests`).
- `README.md` - This instruction file.

---

## Installation on Windows

One installer for all Windows components: `tools/installer_windows/installer_windows.py`. It builds the executables
on the target computer (PyInstaller), so Python and the packages from `requirements.txt` are needed there. Clone or
copy the repository to a **local** drive (not a network share).

        cd /d %USERPROFILE%\Work\privat\focusrite-tools
        python -m venv .venv
        .venv\Scripts\pip install -r requirements.txt
        .venv\Scripts\python tools\installer_windows\installer_windows.py

Without parameters a small window opens with one checkbox per component (pre-selected: what is installed); checked
components are installed or updated, unchecked ones uninstalled. It asks for administrator rights itself.

| Component | What it sets up |
|---|---|
| `launcher` | `fc2_headless_launcher.exe` in `%ProgramFiles%\Focusrite Tools` |
| `launcher-autostart` | logon task (no time limit): start Focusrite Control 2 hidden, then stay as shutdown helper (switches to `standalone` at logoff/shutdown, before FC2 quits) |
| `launcher-shortcuts` | shortcuts "Focusrite Control 2 - Show Window / Hide Window" |
| `switcher` | `focusrite_switcher.exe`, `focusrite_switcher_noconsole.exe`, `config.default.yml` |
| `switcher-autostart` | logon task: profile `computer` (waits for Focusrite Control 2) |
| `switcher-shutdown` | task on shutdown (System event 1074, as SYSTEM): profile `standalone`, best effort |
| `switcher-shortcuts` | shortcuts "Focusrite - Switch to Computer Mode / Standalone Mode" |
| `switcher-shutdown-shortcut` | shortcut "Focusrite - Shut Down (Standalone Mode)" with a red power icon: switch to `standalone`, wait 3 s (`shutdown.delay_seconds`), shut Windows down |
| `notifier-off` | optional: removes the autostart of the Focusrite Notifier (tray icon of the driver package, not needed for audio); uninstall restores it from a backup |

Command line (for scripts and remote use, `--yes` skips the final "Press Enter"):

        installer_windows.py --list
        installer_windows.py --install all --switcher-backend fc2 --yes
        installer_windows.py --uninstall switcher-shutdown --yes
        installer_windows.py --uninstall-all --yes
        installer_windows.py --pair [--qr <hex>]

The installer also removes what the version-1 installer created (`%ProgramFiles%\Focusrite Switcher`, tasks
`Focusrite_Switcher_Startup` / `_Shutdown`) and takes over its `config.yml`. `config.yml`, `fc2_identity.json` and
`error.log` stay in place on uninstall. With the legacy backend, the Focusrite Control Server needs a firewall
exception for clients on the network (`AddFirewallException.cmd` in its `Server` folder).

---

## ?? Development and Testing

### Debian/Ubuntu (Development/Testing)
On Debian-based systems, you can use the `venv` virtual environment setup by installing the `python3-venv` package:

        sudo apt update
        sudo apt install python3-venv
        python3 -m venv .venv
        source .venv/bin/activate
        pip install -r requirements.txt

---

## References

For further details on the Focusrite Control protocol and XML structure, the following resources are used as reference:

- [Focusrite Control API Documentation](docs/focusrite_control_api/focusrite_control_api.md) (Local)
- [Focusrite-Midi-Control](https://github.com/raduvarga/Focusrite-Midi-Control)
- [Focusrite-Midi-Control - device-arrival.xml](https://github.com/raduvarga/Focusrite-Midi-Control/blob/master/example%20xml/device-arrival.xml)
- [Focusrite-Midi-Control - device-set.xml](https://github.com/raduvarga/Focusrite-Midi-Control/blob/master/example%20xml/device-set.xml)
- [companion-module-focusrite-clarett - focusrite-client.js](https://github.com/bitfocus/companion-module-focusrite-clarett/blob/main/focusrite-client.js)
