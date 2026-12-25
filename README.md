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
  characters. The switcher accepts an override in `config.yml` (`network.client_name`).
- **Key** (`client-key`, the approval is bound to it): random 8 digits, generated on first use and stored by the
  tool. The switcher stores it in `config.yml` (`network.client_key`), `send_test` uses the environment variable
  `FOCUSRITE_CLIENT_KEY` or `tools/send_test/client_key.txt`. The key is never derived from the name, as anyone on
  the network could compute it and pose as an approved client. If the stored key is lost, a new one is generated
  and the client has to be approved again.

---

## Project Structure

- `docs/` - Project documentation.
  - `focusrite_control_api/` - Documentation of the Focusrite Control Server XML API.
- `tools/` - Contains individual Focusrite utilities.
  - `lib/fc2_client.py` - Client for Focusrite Control 2 (AES70): discovery, pairing, read/write by role path.
  - `inspect/fc2_inspect.py` - Command line tool for Focusrite Control 2: `discover`, `pair`, `tree`, `get`, `set`.
  - `fc2_prototype/` - Node.js prototype the Python client was derived from.
  - `send_test/` - Tool for testing communication with Focusrite Control Server.
    - `focusrite_send_test.py` - Minimal script to send XML commands to the server.
  - `switcher/` - The Focusrite Switcher tool.
    - `focusrite_switcher.py` - Core automation script.
    - `focusrite_client.py` - Focusrite Control Server API communication module.
    - `install.py` - Automated installer script for Windows deployment.
- `requirements.txt` - Project dependencies.
- `tests/` - Hardware-free unit tests (`python -m unittest discover tests`).
- `README.md` - This instruction file.

---

## ?? Installation & Deployment
(For Switcher tool)

Because Windows safeguards system directories (`C:\Program Files`) and requires elevated permissions for the Task
Scheduler API, you must run the installation locally via an Administrator terminal.

### 1. Move Files to a Local Directory
If you downloaded or cloned this repository onto a network share or network drive, **copy the entire folder to a local
hard drive first** (e.g. into `C:\Users\username\Downloads\focusrite-tools`). Windows security parameters prevent
execution directly from UNC network locations.

### 2. Open an Elevated Command Prompt
1. Press the **Windows Key** on your keyboard.
2. Type `cmd` into the search bar.
3. Right-click on **Command Prompt** and select **"Run as Administrator"**.

### 3. Install Prerequisites & Run Installer
Navigate to your local folder inside the terminal window, set up a virtual environment, install the required packages,
and execute the setup script (replace the path in the first command with your actual local directory path):

        cd /d "C:\Program Files\Focusrite\Focusrite Control\Server"
        AddFirewallException.cmd
        AddFirewallException.cmd
        :: restart might be needed
        
        cd /d "C:\Users\username\Downloads\focusrite-tools\tools\switcher"
        python -m venv .venv
        .venv\Scripts\activate
        pip install -r ../../requirements.txt
        python install.py

### 4. Post-Installation Verification
Open a standard Command Prompt window and execute the following command to manually trigger your new startup task:

        schtasks /run /tn "Focusrite_Switcher_Startup"

The installer also creates:

- **Desktop & Start Menu shortcuts** — "Focusrite - Switch to Computer Mode" and
  "Focusrite - Switch to Standalone Mode" for quick manual profile switching at any time.
- **Shutdown task** (`Focusrite_Switcher_Shutdown`) — automatically switches to the standalone profile
  when Windows shuts down or restarts (triggered by System Event 1074). This task is best-effort: if the
  Focusrite Control Server stops before the task completes, use the desktop shortcut to switch manually
  before shutting down.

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
