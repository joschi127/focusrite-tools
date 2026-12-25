# Roadmap

## Open Issues
- [ ] Fix port probe which is currently sometimes detecting port 49672 though it should be 49672.
- [ ] Move switcher related documentation from the root folder README.md to a dedicated README.md within the
  `tools/switcher/` folder.

## Current Goals
- [x] Restructure project into `focusrite-tools` to accommodate multiple utilities.
- [x] Automate Focusrite Scarlett 18i8 routing profile switching.
- [x] Provide an automated installer for Windows deployment.
- [x] Document development principles and technical specifications.
- [x] Provide a fully working CLI interface for managing routing profiles. (Yay!)
- [x] Finalize installer for Windows deployment (`tools/installer_windows/`, version 2.0.0).

## Version 2: Focusrite Control 2 support (planned)

Decision (2026-12-25): stays in this repository. A new `fc2_client` is added next to the legacy client, the tools on
top (switcher, installer, config, client identity, docs) are shared.

- [x] Prototype on a branch `feature/fc2-client` (Node.js, `tools/fc2_prototype/`): mDNS discovery (`_ocaws._tcp`),
  pairing (X25519 key pair, approval in FC2, QR payload), encrypted WebSocket (libsodium secretstream), AES70
  object tree listing.
- [x] Check with a Scarlett 18i8 (2nd Gen) which controls FC2 exposes (mixes, routing, input mode, presets). If they
  are not sufficient, stay with version 1 and document the result. Result (2026-12-25): sufficient, mixes, routing
  (`None` / `Mix A–E`) and input pad/instrument are writable; no presets. See `docs/focusrite_control_2_api/`.
- [x] Python `tools/lib/fc2_client.py` and `tools/inspect/fc2_inspect.py` (2026-12-25).
- [x] Move `focusrite_client.py` and the client identity helpers to `tools/lib/` (shared by switcher and tools).
- [x] Switcher with selectable backend (`legacy` / `fc2`), profiles as named values instead of item ids, pairing
  command, identity next to the exe (2026-12-25, verified on Windows incl. pairing and a reboot test).
- [x] For FC2 start the app at logon and hide its window (FC2 headless launcher).
- [x] Release `2.0.0` (2026-12-25).

## Open Issues (2.x)

- [x] Profile `standalone` on shutdown via the Start menu: done in-process by the resident launcher (verified on
  audioboy 2026-12-25, `d98a228`: set and verified in 0.1 s before Focusrite Control 2 quit).
- [ ] Profile `computer` at logon after a `standalone` shutdown by the launcher: FC2 reported it as set while the
  interface still passed the inputs through. Cause (verified 2026-12-25): FC2 does not read the mixer back from a
  Scarlett 2nd Gen and only sends changes against the state it believes (after a reboot without any switch it still
  reported `computer` while the interface was in `standalone`). Fix in `26d0a58`: forced writes (nearby value first,
  then the target). Reboot cycle logs are fine; the audible check is still open.
- [x] Launcher: do not wait 60 s for a window when Focusrite Control 2 is already running hidden.

## Future Enhancements
- Add more tools (e.g., gain control, monitor control) to the `tools/` suite.
- Support for other Focusrite Gen 2/3 interfaces.
- Improved error handling for network communication.
- User-configurable routing profiles via a simple config file.
