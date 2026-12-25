// Pairing with Focusrite Control 2 (onboarding endpoint, FocusriteAuthenticationAgent). Agent definition adapted from
// alexanderdalesio/focusrite-control-2-api, src/pair.js (MIT License).
// Pairing with FC2. Run 1 (no argument): request approval -> approve in FC2, then FC2 shows a QR code.
// Run 2: node pair.mjs <qr-hex>  -> sends the QR payload to complete pairing.
import { WebSocketConnection, RemoteDevice, define_custom_class } from 'aes70';
import WebSocket from 'ws';
import sodium from 'libsodium-wrappers';
import { OcaString } from 'aes70/src/OCP1/OcaString.js';
import { OcaUint16 } from 'aes70/src/OCP1/OcaUint16.js';
import { createType } from 'aes70/src/OCP1/createType.js';
import { discover, identity, CLIENT_NAME } from './common.mjs';

const OcaBinaryString = createType({
  isConstantLength: false, canEncode: (v) => v instanceof Uint8Array, encodedLength: (v) => 2 + v.byteLength,
  encodeTo(dv, pos, v) { dv.setUint16(pos, v.byteLength, false); new Uint8Array(dv.buffer, dv.byteOffset, dv.byteLength).set(v, pos + 2); return pos + 2 + v.byteLength; },
});
const AuthenticationAgent = define_custom_class('FocusriteAuthenticationAgent', 3, '1.2.65535.0.4878.1', 1, 'OcaAgent', [
  ['RequestApproval', 3, 1, [OcaBinaryString, OcaBinaryString], [OcaString]],
  ['SendQRData', 3, 2, [OcaBinaryString], [OcaString]],
  ['GetOnboardingState', 3, 3, [], [OcaString]],
  ['GetApiVersion', 3, 4, [], [OcaUint16]],
], [], []);

const fc2 = await discover(); const id = await identity();
console.log('FC2', fc2.host, 'onboarding', fc2.onboardingPort, 'client', CLIENT_NAME, 'pub', id.publicKeyHex.slice(0, 12) + '…');
const conn = await WebSocketConnection.connect({ url: `ws://${fc2.host}:${fc2.onboardingPort}/` }, WebSocket);
const dev = new RemoteDevice(conn, [AuthenticationAgent]); dev.set_keepalive_interval(1);
try {
  const members = await dev.Root.GetMembers();
  const agent = dev.resolve_object(members.find((m) => Number(m.ONo ?? m.MemberObjectIdentification?.ONo) === 4096));
  console.log('API version', await agent.GetApiVersion());
  const state = await agent.GetOnboardingState(); console.log('onboarding state', state);
  const qr = process.argv[2];
  if (!qr) {
    if (state !== 'ready') { console.log('not ready, state', state); process.exit(0); }
    const nonce = sodium.randombytes_buf(sodium.crypto_box_NONCEBYTES);
    const enc = sodium.crypto_box_easy(sodium.from_string(CLIENT_NAME), nonce, sodium.from_hex(fc2.publicKey), id.privateKey);
    const payload = new Uint8Array(nonce.length + enc.length); payload.set(nonce); payload.set(enc, nonce.length);
    console.log('>>> Bitte Anfrage in FC2 freigeben ...');
    console.log('decision', await agent.RequestApproval(id.publicKey, payload));
  } else {
    console.log('QR decision', await agent.SendQRData(sodium.from_hex(qr.trim())));
  }
} finally { try { dev.close(); } catch {} try { conn.close(); } catch {} }
