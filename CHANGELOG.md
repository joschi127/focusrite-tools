# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.1.0] - 2026-12-26

Reliable `standalone` when the computer is switched off, verified on audioboy (Scarlett 18i8 2nd Gen, Focusrite
Control 2 1.1250, Windows 11) by listening: shutdown via the Start menu and via the new shortcut both left the
inputs on the headphones; at logon `computer` again; three reboot cycles without errors. During a Start-menu
shutdown Windows shows for a few seconds that it is waiting for applications to close (the helper's wait).

### Added
- Shortcut "Focusrite - Shut Down (Standalone Mode)" (installer component `switcher-shutdown-shortcut`, red power
  icon from `tools/installer_windows/icons/make_power_icon.py`): `focusrite_switcher.exe shutdown` switches to
  `standalone`, waits `shutdown.delay_seconds` (3 s) and shuts Windows down. Reason: at power-off Windows removes the
  Scarlett about 1 s after the shutdown starts; via the Start menu the values were confirmed by Focusrite Control 2
  but did not reach the interface (audioboy 2026-12-26).

### Changed
- Shutdown helper: at logoff not forced (fewer device writes) and waits 1.5 s after switching before Windows asks
  Focusrite Control 2 to end, so it can send the values to the interface (to be verified with a Start-menu shutdown).
- FC2 headless launcher stays resident as a shutdown helper: it is asked first at logoff/shutdown
  (`SetProcessShutdownParameters` 0x3FF) and switches to `standalone` in-process (config, profile and identity loaded
  at start; starting another process fails during logoff with `0xC000026B`). Verified on audioboy with a shutdown
  via the Start menu, where Focusrite Control 2 quits too early for the SYSTEM shutdown task. Logon task without
  time limit; the launcher bundles the switcher modules.
- Switcher (fc2): forced writes by default: each value is first set to a nearby value, then to the target. FC2 only
  sends changes against the state it believes the device has, and for a Scarlett 2nd Gen that state can be stale
  (it does not read the mixer back), e.g. after a switch while FC2 was quitting at logoff.
- Launcher `show` starts Focusrite Control 2 if it is not running (the logon task cannot be started again while
  the resident helper runs).

## [2.0.0] - 2026-12-25

Support for Focusrite Control 2 (AES70) next to the legacy Focusrite Control 3.x, one Windows installer for all
components. Verified on Windows 11 with Focusrite Control 2 1.1250, driver 4.150 and a Scarlett 18i8 (2nd Gen):
pairing, profiles via exe and shortcuts, logon tasks, and a reboot test (shutdown task set `standalone`, logged by
SYSTEM, the interface kept it over the reboot; logon set `computer` with Focusrite Control 2 started hidden).

### Added
- Switcher activity log `%ProgramData%\focusrite-tools\switcher.log` (every switch with user, e.g. `AUDIOBOY$`
  for the shutdown task); the installer creates the folder writable for users.
- Installer component `notifier-off` (optional): disables the autostart of the Focusrite Notifier (tray icon of the
  Focusrite driver package) and stops it; uninstalling the component restores the autostart entry from a backup
  (`focusrite_notifier_autostart.txt`). Not applied in the reference setup. The notifier opens no network port, so it cannot
  replace Focusrite Control 2 for the client (checked with driver 4.150).
- FC2 client and switcher: direct connection by IP or host name without mDNS (`find_server()`, `fc2.host`,
  `--host`). Ports and public key of FC2 are stored in the identity file after pairing or any mDNS discovery;
  falls back to mDNS if the stored port is closed. Verified: direct connection by IP in 0.03 s.
- Windows installer for all components (`tools/installer_windows/installer_windows.py`): FC2 headless launcher and
  switcher with their logon/shutdown tasks and shortcuts as separate components; install, update and uninstall
  single components or all; small window with checkboxes or command line (`--list`, `--install`, `--uninstall`,
  `--uninstall-all`, `--switcher-backend`, `--pair`). Installs to `%ProgramFiles%\Focusrite Tools` and removes the
  version-1 installation. Replaces `tools/switcher/install.py`.
- FC2 headless launcher (`tools/fc2_launcher/fc2_headless_launcher.py`): starts Focusrite Control 2 at logon and
  hides its window (FC2 has no service or tray mode), `show` / `hide` commands.
- Switcher backend selection (`backend: legacy | fc2` in `config.yml`, default `legacy`, existing `config.yml` files
  keep working). With `fc2` the switcher talks to Focusrite Control 2: profiles in `profiles_fc2` as maps of role
  path -> value (defaults `computer` / `standalone` equivalent to the legacy presets "System Playback" / "8 Channel
  Analogue" on Mix A), set in one batch and read back (mismatches logged to `error.log`); discovery and connection
  are retried for `fc2.wait_seconds` (default 60). The key pair is stored in `fc2_identity.json` next to
  `config.yml`/the exe (shared by the logon task as user and the shutdown task as SYSTEM) and is only created by
  `focusrite_switcher pair` (approval in FC2, then QR code content via `--qr <hex>`, prompt or optional screenshot
  reading with Pillow + zxing-cpp); if it is missing or FC2 answers HTTP 404 the switcher shows a warning to pair.
  New options `--dry-run` / `DRY_RUN=1`, `--config`, `--backend`, `--identity`, `--host`. Dry run of both profiles
  verified against FC2 1.1250 (Scarlett 18i8 2nd Gen); later verified on Windows (see
  2.0.0 above); reading the QR code from the screen is not tested.
- Unit tests for the switcher configuration, the FC2 backend logic (fake client) and the client identity rule.
- Python client for Focusrite Control 2 (`tools/lib/fc2_client.py`): mDNS discovery (zeroconf), pairing, encrypted
  AES70 session (PyNaCl, websockets), own OCP.1 encoding, objects by role path with lazy loading, batched reads and
  writes (`get_many` / `set_many`, switch positions by name). Client name `focusrite-tools-<computer name>`, key pair
  stored per user (`%APPDATA%` or `~/.config/focusrite-tools/fc2_identity.json`).
- Command line tool `tools/inspect/fc2_inspect.py` (`discover`, `pair`, `tree`, `get`, `set`) and hardware-free unit
  tests in `tests/`. Verified against FC2 1.1250 with a Scarlett 18i8 (2nd Gen): full tree with values in 1.4 s,
  gain, pan, mute, instrument and output routing written and restored.
- Focusrite Control 2 prototype (`tools/fc2_prototype/`, Node.js): mDNS discovery, pairing (approval + QR code),
  encrypted AES70 session, object tree dump and write test. Verified with FC2 1.1250 and a Scarlett 18i8 (2nd Gen):
  mixes (gain, pan, mute, solo), output routing (`None` / `Mix A–E`), input pad and instrument are readable and
  writable. Documented in `docs/focusrite_control_2_api/` incl. the full object tree.

### Changed
- `focusrite_client.py` moved from `tools/switcher/` to `tools/lib/`; the client name rule and the legacy key
  generator are shared in `tools/lib/client_identity.py` (behaviour unchanged). The switcher imports from `tools/lib`;
  `install.py` passes `--paths ../lib` to PyInstaller and collects PyNaCl, websockets and zeroconf if installed.
- `fc2_client`: `Fc2Identity.load()` / `create()`, `Fc2NotPairedError` for HTTP 404.

## [1.0.0] - 2026-12-25

### Documentation
- Added a "Compatibility" section to `README.md`: the tools require the legacy Focusrite Control 3.x (Focusrite
  Control Server); Focusrite Control 2 (1.x) has no Control Server and no XML API. Verified on 2026-12-25 with a
  Scarlett 18i8 (2nd Gen): no response from Focusrite Control 2 1.1250, everything working again after installing
  Focusrite Control 3.27.0 (server on TCP 49670, also reachable from the local network); read and write (routing
  presets) verified from another computer.
  Notes on the Focusrite Control 2 protocol (AES70/OCA) and links to unofficial projects for it.
- API documentation: note that it applies to Focusrite Control 3.x only, the server replies with lowercase hex
  length prefixes, new clients get `<approval … type="request" authorised="false"/>`, and some values contain raw
  control characters that must be stripped before XML parsing (new pitfall point 5).
- `.junie/AGENTS.md`: removed the outdated `flash_hardware` guidance, corrected the port range (49670–50000) and the
  framing (no trailing newline), added the Focusrite Control 2 note.

### Changed
- Client identity for all tools: the name shown in Focusrite Control is now `focusrite-tools-<computer name>`
  (lowercase, `a-z0-9` only, computer name cut to 15 characters) instead of the fixed `focusrite-tools`; new helpers
  `default_client_name()` and `generate_client_key()` in `focusrite_client.py`. `FocusriteClient` now requires a
  `client_key` (the fixed default `12345678` was removed). The switcher supports `network.client_name` in
  `config.yml` (null = derived name). `send_test` no longer uses the hard-coded key `12345678`: it reads
  `FOCUSRITE_CLIENT_KEY` or generates and stores a random key in `tools/send_test/client_key.txt` (git-ignored), and
  accepts host and port as arguments. Clients have to be approved once more under the new name.
- Changed the post-installation initial hardware switch from `standalone` to `computer` in `install.py`. The
  computer is running during installation, so switching to the computer profile immediately after deployment is
  the correct initial state. The standalone profile will be applied automatically on the next shutdown via the
  shutdown task, or manually via the new desktop shortcut.

### Added
- Added two Start Menu and Desktop shortcuts for manual profile switching: "Focusrite - Switch to Computer Mode"
  and "Focusrite - Switch to Standalone Mode". Both shortcuts point to `focusrite_switcher_noconsole.exe` with
  the respective profile argument (`computer` / `standalone`). Created automatically by `install.py` in the
  all-users Start Menu (`%ProgramData%\Microsoft\Windows\Start Menu\Programs\Focusrite Switcher`) and on the
  current user's Desktop.
- Added a Windows shutdown task (`Focusrite_Switcher_Shutdown`) to `install.py`. The task is registered via
  Task Scheduler with an Event Log trigger on System Event ID 1074 (shutdown/restart initiated by user or OS),
  which fires as early as possible when the computer is being shut down — before most services stop. It runs
  `focusrite_switcher_noconsole.exe standalone` as the SYSTEM account so it is not blocked by UAC or the
  interactive session ending first. This task is best-effort: the Focusrite Control Server may already be
  stopping at that point. Users can also switch manually using the new desktop shortcut before shutdown.

### Removed
- Removed the `<client_command type="flash_hardware"/>` line from `config.default.yml` (standalone
  profile). This command does not exist in the Focusrite Control API for Scarlett (2nd/3rd Gen) devices. The
  Focusrite Control Server automatically persists every `<set>` change to the hardware at all times — there is no
  separate "flash" or "save to hardware" step. The official Focusrite Control user guides confirm this behaviour.
  Documented in `docs/focusrite_control_api/focusrite_control_api.md` (new pitfall point 6 in the "Common pitfalls
  and behaviors" section).
- Removed the incorrect "One-Time Hardware Preparation" section and the NVRAM/flash paragraph from `README.md`.
  The Focusrite Control Server automatically persists all routing changes to hardware at all times; no separate
  flash or save step exists or is needed.

### Fixed
- FC2 headless launcher: start Focusrite Control 2 detached, without the one-file bootloader's DLL directory and
  environment; before, FC2 locked the launcher's temporary `_MEI` folder and the launcher hung on a "Failed to
  remove temporary directory" warning. Verified on audioboy, including a reboot: shutdown task (profile
  `standalone`) ran 1 s after event 1074 with result 0, at logon FC2 started hidden and profile `computer` was set.
- Windows installer: bundle `_cffi_backend` (needed by PyNaCl, the switcher exe failed to start without it), quieter
  PyInstaller output, and keep the new desktop shortcuts when cleaning up the version-1 installation.
- Fixed `focusrite_switcher.py` failing with `[Errno 32] Broken pipe` on the second `<set>` command whenever
  the first command triggers a routing-profile change (e.g. `<item id="6" value="8 Channel Analogue"/>`).
  Root cause: `FocusriteClient.subscribe()` called `_drain()` after sending `<device-subscribe>`, which read the
  ~120 KB full-state dump that the server pushes immediately after subscription. Consuming this dump caused the
  server to close the TCP connection as soon as it finished applying the first routing change. Fixed by removing
  the `_drain()` call from `subscribe()` — it now just sends the subscribe frame and sleeps, exactly as the
  reference `focusrite_send_test.py` does. The deferred state dump is collected together with the command
  responses by the final `receive()` call at the end of `execute_commands()`. Verified live against the real
  Scarlett 18i8 server: all three profile commands now succeed and ~58 KB of device state is returned.
- Fixed device id always resolving to `"0"` instead of the correct value (e.g. `"2"`) when parsing the
  `<device-arrival>` handshake response. The previous regex `<device[^>]+\bid="(\d+)"` was greedy: it skipped
  past the correct `id="2"` attribute on `<device id="2" … bus-id="0" …>` and matched the `bus-id="0"` attribute
  instead (because `-` is a non-word character, giving `\b` a false boundary immediately before `id`). Fixed by
  using the more specific pattern `<device-arrival[^>]*>\s*<device\s+id="(\d+)"` (primary) with a bare
  `<device\s+id="(\d+)"` as fallback, and added an explicit console warning when the fallback fires so that
  future regressions are immediately visible. Applied to both `parse_device_id()` in `focusrite_client.py` and
  the inline parsing in `focusrite_send_test.py`. Verified live against the real Scarlett 18i8 server — device
  id is now correctly read as `"2"` and all commands are sent with `devid="2"`.
- Fixed all commands failing when the Focusrite Control Server registers the device with an id other than `"1"`
  (e.g. `id="2"`). Both `focusrite_send_test.py` and `focusrite_switcher.py` / `focusrite_client.py` now read the
  `<device-arrival>` element from the handshake response and dynamically use the reported device id for all
  subsequent `<device-subscribe>` and `<set devid="...">` commands instead of the previously hardcoded `"1"`.
  A new helper `parse_device_id(response)` in `focusrite_client.py` centralises this parsing and falls back to
  `"1"` when no `<device>` element is found (keeps backward-compatibility with servers that omit the element).
- Fixed: In `load_config`, when `config.default.yml` could not be loaded, throw a fatal error including the path
  of the file which could not be found or read.
- Fixed `KeyError: 'host'` when running the compiled `focusrite_switcher.exe` on Windows. The application was
  incorrectly calculating its installation directory as the temporary folder used by PyInstaller during
  execution, causing it to miss the `config.yml` and `config.default.yml` files. It now correctly resolves the
  application directory based on the executable path when frozen.
- Fixed `focusrite_switcher.py` failing to apply the `System Playback` routing-profile switch (while
  `8 Channel Analogue` worked). The real cause was the `network.timeout` value (used for the TCP port scan in
  `find_active_server_port()`) being too short at `0.02s`, which made server detection/connection unreliable.
  Raising it to `0.2s` in `config.default.yml` (and `config.yml`) resolves the issue.
- Fixed `focusrite_switcher.py` reporting `WARNING: No response received for command: ...` and appearing not to
  work even though the routing-profile switch was actually applied. A `<set>` command does not produce its own
  reply (the server applies it silently and only reflects the new value in its state dump), so the per-command
  "expect a response, otherwise warn" logic was a false alarm. The switcher now sends all commands without
  expecting per-command replies and confirms the result with a single trailing `<keep-alive/>` state read.
  Additionally, a routing-profile change (`<item id="6">`) can make the server briefly reset the connection
  while it reconfigures; this connection drop during the final confirmation is now tolerated instead of being
  logged as a fatal error and exiting.

### Added
- Documented the dynamic device id (`devid`) in `docs/focusrite_control_api/focusrite_control_api.md`: added a new
  "How to Determine the Device Id" section explaining that the `id` attribute of the `<device>` element inside
  `<device-arrival>` is the `devid` to use in all subsequent `<device-subscribe>` and `<set>` commands, that it is
  not always `"1"`, and included a parsing tip to avoid matching `bus-id` and similar attributes by mistake. Also
  added point 6 to the "Common pitfalls and behaviors" list with the same guidance.
- Added MIT LICENSE file to the project root.
- Documented two additional Focusrite Control Server behaviors in
  `docs/focusrite_control_api/focusrite_control_api.md`: a `<set>` command produces no per-command reply (the
  server applies it silently and only reflects the value in its state dump), and a routing-profile change
  (`<item id="6">`) briefly resets the connection while the server reconfigures.
- Added a `network.client_key` configuration option for the switcher tool (default `null` in
  `config.default.yml`). When the value is still `null`, `focusrite_switcher.py` auto-generates a random
  8-digit client key on startup and persists it to `config.yml` so the Focusrite Control approval stays stable.

### Changed
- Updated `install.py` to create two executables: `focusrite_switcher.exe` (with console) and
  `focusrite_switcher_noconsole.exe` (without console).
- Updated Windows startup task to use the `noconsole` version for a cleaner background experience.
- Updated `install.py` to copy `config.default.yml` to the target installation directory.
- Updated `install.py` to change the working directory to the target installation directory before running the
  hardware initialization flash and revert to the original directory afterwards.
- Aligned `focusrite_switcher.py` with the reference script `focusrite_send_test.py` by sending all commands
  first and reading the server response only once at the end instead of after every command:
  `FocusriteClient.send_command()` no longer reads per command, a new public `FocusriteClient.receive()` method
  performs a single read, and `execute_commands()` sends every command and then reads once.
- Moved all Focusrite Control Server communication out of `focusrite_switcher.py` into a new reusable
  `tools/switcher/focusrite_client.py` module (`FocusriteClient`, `frame()`, `find_active_server_port()`).
- Updated `focusrite_switcher.py` to use the cleaned-up and fixed protocol via `focusrite_client.py`: correct
  6-digit uppercase hex length-prefix framing (no trailing newline), a `client-key` handshake, the mandatory
  `<device-subscribe devid="N" subscribe="true"/>` step before sending commands, and a warning when the server
  reports `authorised="false"` (client not yet approved in the Focusrite Control desktop application).
- `focusrite_send_test.py` was intentionally kept standalone and untouched as a simple one-file testing script.

### Added
- Documented how to switch the analogue input mode between `Line` and `Inst` via the `<mode>` element (e.g. id `799`
  for `Analogue 1`) in `docs/focusrite_control_api/focusrite_control_api.md`, including the selectable `<enum>` values
  and the `<set devid="1"><item id="799" value="..."/></set>` command syntax.
- Documented how to switch the routing profile (preset) via the `<preset>` element (id `6`) in
  `docs/focusrite_control_api/focusrite_control_api.md`, including the selectable `<enum>` values and the
  `<set devid="1"><item id="6" value="..."/></set>` command syntax.

### Fixed
- Identified the true reason `<set>` commands had no effect: a live test against a real Scarlett 18i8 server showed
  the server replies with `<approval ... authorised="false"/>`. While the client is not approved/trusted in the
  Focusrite Control desktop application, the server silently ignores every `<set>` (framing, `subscribe="true"`
  subscription and the `<set>`/`<item>` syntax were all already correct). Approval is bound to the `client-key`, so
  it only needs to be granted once. Updated `focusrite_send_test.py` to detect and warn on the approval status and
  documented the requirement in `docs/focusrite_control_api/focusrite_control_api.md`.
- Fixed `<set>` commands still being silently ignored by the Focusrite Control Server: the `<device-subscribe>`
  element requires the `subscribe="true"` attribute (`<device-subscribe devid="N" subscribe="true"/>`); a bare
  `<device-subscribe devid="N"/>` does not establish a real subscription, so all `<set>` commands were ignored.
  Confirmed against the authentic reverse-engineered client `raduvarga/Focusrite-Midi-Control` (`TCPListener.swift`).
  Also clarified that the `<set devid="N"><item id="X" value="V"/></set>` syntax is correct (no `<setvalue>` command
  exists). Updated `focusrite_send_test.py` and `docs/focusrite_control_api/focusrite_control_api.md` accordingly.
- Fixed `<set>` commands being silently ignored by the Focusrite Control Server. A client must now send
  `<device-subscribe>` after the handshake before any `<set>` command is accepted, and the `Length=XXXXXX `
  prefix must use 6-digit uppercase hexadecimal (no trailing newline). Updated `focusrite_send_test.py` and the
  "How to Control Input Volume (Gain)" section in `docs/focusrite_control_api/focusrite_control_api.md` accordingly.

### Added
- Added response parsing to `focusrite_send_test.py` to extract and print specific item values (IDs 55, 798, 799) for
  easier verification of changes.
- Added technical references for Focusrite protocol implementation in `README.md` and `.junie/AGENTS.md`.
- Added local Focusrite Control API documentation under `docs/focusrite_control_api/`, including XML dumps and usage
  guides.
- Improved Focusrite Control Server communication by handling delayed full-state dumps that arrive only after the first
  command.
- Simplified `focusrite_send_test.py` to send both handshake and command before awaiting a unified response.
- Updated `focusrite_switcher.py` to handle large multi-packet responses by resetting the receive timeout upon data
  arrival.

### Changed
- Renamed configuration key `routing` to `profiles`
- Updated `focusrite_switcher.py` to match the new configuration format using `profiles` and handle any profile name
  from CLI.

### Added
- Project restructuring into `focusrite-tools`, making `focusrite-switcher` one of multiple potential tools.
- New directory structure: `tools/switcher/` contains the switcher logic and snapshot files.
- Markdown formatting rule: All `.md` files now maintain a maximum line length of 120 characters.
- Warning mechanism in `focusrite_switcher.py` to notify the user (via MessageBox on Windows or console otherwise) when
  no response or a timeout occurs during server communication.

### Changed
- Removed hardcoded configuration defaults from `focusrite_switcher.py`.
- Switched to reading default configuration from `tools/switcher/config.default.yml`.
- Added support for `~` (null) in `config.yml` to fall back to `config.default.yml` values.
- Updated `install.py` to support the new project structure and correctly locate `focusrite_switcher.py` and snapshot
  files.
- Renamed the project focus from a single tool to a suite of Focusrite-related utilities.
- Moved `install.py` to `tools/switcher/` directory as it is specific to the switcher tool.

### Fixed
- Performance issue in `focusrite_switcher.py` where sending routing commands took a long time due to waiting for
  server responses that were not always sent.
- Prevented `focusrite_switcher.py` from overwriting `~` (null) values and missing keys in `config.yml` with defaults.
- Fixed configuration path resolution in `focusrite_switcher.py` to correctly locate files when imported or launched
  from different directories.

### Added
- Successfully initialized `.venv` using `virtualenv` and installed Linux-compatible dependencies (`PyYAML`,
  `PyInstaller`).

### Changed
- Made `pywin32` and `pyinstaller` optional dependencies in `requirements.txt`, only installing them on Windows.
- Updated `install.py` to gracefully skip Windows-specific steps (Task Scheduler registration) when `pywin32` is not
  installed.

### Changed
- Switched recommendation for Debian-based systems from `python3-virtualenv` to `python3-venv` for better standard
  library alignment.
- Recommendation to install `python3-venv` globally on Debian-based systems to simplify virtual environment setup.
- Debian/Ubuntu specific setup instructions in `README.md`.

### Changed
- Renamed virtual environment directory from `venv` to `.venv` for better standard compliance.
- Updated `README.md` and `.gitignore` to reflect the new `.venv` directory name.

### Added
- Python virtual environment (`venv`) support for isolated dependency management.
- Detailed venv setup instructions in `README.md`.
- Updated technical specifications in project guidelines to recommend `venv`.
- Robust TCP communication: implemented clearing of the initial greeting buffer and waiting for server responses for
  each command, porting logic from `test_send_snapshot.py`.
- Caching of the last successful TCP port to `config.yml` to speed up future server discovery.
- `last_successful_port` configuration key under the `network` section.
- config.example.yml with default values.
- Default execution mode `playback_only` when no command-line arguments are provided.
- Added YAML configuration support via `config.yml`.
- Implemented automatic configuration creation with default values.
- Implemented intelligent configuration merging to restore missing keys from defaults while preserving user changes.
- Added `PyYAML` dependency to `requirements.txt`.
- Added platform-agnostic fallback for `win32gui` during testing and non-Windows environments.
- Created `CHANGELOG.md` to track project changes.
- Updated `.junie/guidelines.md` (now `AGENTS.md`): translated to English and added detailed "Development
  Principles" and "Technical Specifications" based on the existing codebase and README.

### Removed
- Removed temporary `get-pip.py` bootstrap script and accidentally created files.

### Changed
- Moved `config.yml` to `.gitignore` and added `config.example.yml` as a template.
- Renamed `.junie/guidelines.md` to `.junie/AGENTS.md`.
- Updated root `.gitignore` to use `/venv/` instead of `/.venv/` to match the project's virtual environment
  directory name.

### Fixed
- Resolved `ModuleNotFoundError: No module named 'yaml'` by ensuring `PyYAML` is installed in the environment.
