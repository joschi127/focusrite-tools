# Focusrite Control 2 API (AES70)

Findings from the prototype in [`tools/fc2_prototype/`](../../tools/fc2_prototype/), verified on 2026-12-25 with
Focusrite Control 2 1.1250 on Windows 11 and a Scarlett 18i8 (2nd Gen), firmware `0.0.1583`, controlled from another
computer on the local network (Debian, Node.js 20). Read and write work.

Background and existing implementations (both MIT, tested with 4th Gen devices only):

- [alexanderdalesio/focusrite-control-2-api](https://github.com/alexanderdalesio/focusrite-control-2-api)
  (`docs/PROTOCOL.md`, `src/pair.js`, `src/secure-transport.js`)
- [brendlij/focusrite-control-service](https://github.com/brendlij/focusrite-control-service)
  (`docs/FC2-BEHAVIOR.md`: Windows behaviour of FC2)


## Overview

- The AES70 server lives inside the **Focusrite Control 2 app** (no Windows service). It only exists while the app
  runs in a logged-in session; closing the window quits the app and the server, minimising keeps it running.
- Two WebSocket endpoints (TCP, all interfaces, typically 58322 and 58323, may change within 58322–59321):
  - **onboarding** endpoint: unencrypted AES70, used for pairing only
  - **secure** endpoint: encrypted AES70 for control
- Paired clients are stored in `%APPDATA%\Focusrite\Focusrite Control 2\settings.xml`
  (`<RemoteConnection><RemoteClients><RemoteClient publicKey="…"/>`).


## Discovery (mDNS)

FC2 announces `_ocaws._tcp.local`, e.g.:

        PTR _ocaws._tcp.local -> fc2-6c9e23bb8c82._ocaws._tcp.local
        SRV port=58323 (onboarding), target=Audioboy.local
        TXT version=2, publicKey=<64 hex chars, server X25519 public key>, securePort=58322

The QR code under *Preferences → Remote devices* (without a pending request) only contains the download link of the
mobile app, not pairing data.


## Pairing (once per client)

1. The client creates an X25519 key pair (libsodium `crypto_kx_keypair`) and keeps it. The public key identifies the
   client from now on (this replaces the `client-key` of the legacy API).
2. Connect to `ws://<host>:<onboardingPort>/` (plain AES70). `Root.GetMembers()` contains object number **4096**, the
   custom class `FocusriteAuthenticationAgent` (class id `1.2.65535.0.4878.1`, methods at level 3):
   `RequestApproval(publicKey, payload)` (index 1), `SendQRData(data)` (2), `GetOnboardingState()` (3),
   `GetApiVersion()` (4); binary arguments are encoded as 16-bit length + bytes.
3. `GetOnboardingState()` returns `ready`. `RequestApproval` sends the client public key and
   `nonce || crypto_box_easy(clientName, nonce, serverPublicKey, clientPrivateKey)`. FC2 shows the request with the
   client name (here `focusrite-tools-<computer name>`, same rule as version 1); the call returns `approved` once the
   user allows it.
4. FC2 then shows a QR code ("QR-Code scannen", state `scanning`). Its content is a hex string (128 characters seen);
   `SendQRData(bytes)` returns `approved` and pairing is complete. The prototype decodes a photo of the QR code.


## Secure session

1. Session keys: `crypto_kx_client_session_keys(clientPublicKey, clientPrivateKey, serverPublicKey)`. FC2 uses
   **`sharedRx` for both directions**.
2. Connect to `ws://<host>:<securePort>/<client public key hex>` (Origin `capacitor://localhost`). An unknown client
   gets HTTP 404.
3. Both sides use libsodium `crypto_secretstream_xchacha20poly1305`. Each side sends its 24-byte header once, then
   records: 2-byte big-endian length + ciphertext, at most 1283 plaintext bytes per record.
4. Handshake: client sends a random 32-byte nonce, server sends its nonce, client echoes the server nonce, server
   echoes the client nonce. After that the records carry AES70 (OCP.1) messages.
5. **Pitfall:** FC2 sends its header and nonce **immediately** after the WebSocket upgrade. The message handler must
   be attached synchronously in the `open` event; attaching it later loses the first frame and FC2 closes the
   connection (code 1006) during the handshake.


## Object tree of the Scarlett 18i8 (2nd Gen)

1246 objects, full dump with values: [scarlett-18i8-2nd-gen-tree.txt](scarlett-18i8-2nd-gen-tree.txt). Objects are
addressed by role path (object numbers may differ between devices and versions).

| Role path | Class | Meaning |
|---|---|---|
| `DeviceInfo/ProductName`, `SerialNumber`, `FirmwareVersion` | `OcaStringSensor` | device info |
| `Inputs/1..18/Name`, `Type`, `Level`, `Peak`, `Clipping` | sensors | Analogue 1–8, S/PDIF 1–2, ADAT 1–8 |
| `Inputs/1..4/Pad` | `OcaBooleanActuator` | pad (Analogue 1–4) |
| `Inputs/1..2/Instrument` | `OcaBooleanActuator` | Inst/Line (Analogue 1–2) |
| `Mixes/0..4/Name`, `Gain`, `Mute` | `OcaStringSensor`, `OcaGain` (−128…+6 dB), `OcaMute` | Mix A–E |
| `Mixes/0..4/Channels/<n>/Gain`, `Pan`, `Mute`, `Solo` | `OcaGain`, `OcaPanBalance`, `OcaMute`, bool | channels (*) |
| `Outputs/1..8/Name`, `Type`, `Level` | sensors | Output 1–2 (monitor), Headphones 1, Headphones 2, S/PDIF 1–2 |
| `Outputs/1..8/RoutedSource` | `OcaSwitch` | source: `None`, `Mix A` … `Mix E` |
| `Outputs/1..2/Gain` | `OcaGain` (−127…0 dB) | monitor output level |
| `AutoGain/…`, `Settings` | – | not relevant for the 2nd Gen |

(*) 18 channels per mix: Analogue 1–8, Playback 1–2, ADAT 1–8 (`Channels/0..9`, `18..25`); pan −1…1.
`OcaMute` state: 1 = muted, 2 = unmuted. Not exposed: routing presets, sample rate, clock source.

Differences to the legacy API: every output is fed by a mix (no direct "Playback 1 → Output 1" routing) and there are
no presets; a profile is a list of named values (e.g. "computer" = Mix A only Playback 1–2, outputs on Mix A;
"standalone" = Mix A with Analogue 1–8 and Playback 1–2).

State after FC2 reset the interface (migration from the legacy software): Mix A and B with Analogue 1–2 and
Playback 1–2 at 0 dB, the rest at −128 dB; monitor and headphone outputs on Mix A, S/PDIF on `None`.


## Write test (2026-12-25)

Set, read back on the same session and restored, visible in the FC2 UI at once:

| Object | Before | Set | Restored |
|---|---|---|---|
| `Mixes/0/Channels/2/Gain` (Mix A, Analogue 3) | −128 dB | −10 dB | −128 dB |
| `Inputs/1/Instrument` | false | true | false |
| `Outputs/7/RoutedSource` (S/PDIF 1) | 0 (`None`) | 1 (`Mix A`) | 0 |


## Python client

`tools/lib/fc2_client.py` implements this document (PyNaCl, websockets, zeroconf, own OCP.1 encoding). Objects are
addressed by role path and loaded lazily along the path; reads and writes of several objects go out in one message.

        python tools/inspect/fc2_inspect.py discover
        python tools/inspect/fc2_inspect.py pair                 # then: pair --qr <hex content of the QR code>
        python tools/inspect/fc2_inspect.py tree --values --out tree.txt
        python tools/inspect/fc2_inspect.py get Outputs/1/RoutedSource Mixes/0/Channels/8/Gain
        python tools/inspect/fc2_inspect.py set Outputs/7/RoutedSource "Mix A" Mixes/0/Channels/2/Gain -10

Values: gain and pan as numbers, mute `true` = muted, switches as position number or name. The key pair is stored per
user in `%APPDATA%\focusrite-tools\fc2_identity.json` or `~/.config/focusrite-tools/fc2_identity.json`
(override with `--identity` or `FOCUSRITE_FC2_IDENTITY`); the JSON format is the same as the prototype's
`identity.json`, plus `server` (host, ports, public key of FC2) after the first discovery. With `--host` (IP or host
name) `find_server()` then connects directly without mDNS. Unicast DNS-SD queries to FC2 (port 5353) get no answer
(tested 2026-12-25), so the very first discovery needs mDNS in the same network.


## Prototype

`tools/fc2_prototype/` (Node.js ≥ 20, `npm install` in that folder):

- `node discover.mjs`: find FC2 via mDNS (read-only)
- `node pair.mjs`: request approval; then `node pair.mjs <qr-hex>` with the QR content to finish pairing. The key
  pair is stored in `identity.json` (git-ignored, contains the private key).
- `node tree.mjs`: dump the object tree to `tree.txt` (read-only)
- `node writetest.mjs`: the write test above (changes values and restores them)

