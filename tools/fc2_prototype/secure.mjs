// Secure Focusrite Control 2 session: XChaCha20-Poly1305 secretstream records over a WebSocket, AES70 on top.
// Adapted from alexanderdalesio/focusrite-control-2-api, src/secure-transport.js (MIT License),
// https://github.com/alexanderdalesio/focusrite-control-2-api
import sodium from 'libsodium-wrappers';
import WebSocket from 'ws';
import { RemoteDevice } from 'aes70';
import { WebSocketConnectionBase } from 'aes70/src/controller/websocket_connection_base.js';

const RECORD_PLAINTEXT_LIMIT = 1283;

class SecureConnection extends WebSocketConnectionBase {
  constructor(ws, options, key) {
    super(ws, options);
    this.key = key;
    this.buffer = new Uint8Array(0);
    this.pullState = null;
    this.sentHeader = false;
    this.stage = 0; // 0: wait for server nonce, 1: wait for echo of our nonce, 2: AES70 data
    this.ready = new Promise((resolve, reject) => { this.resolveReady = resolve; this.rejectReady = reject; });
    const push = sodium.crypto_secretstream_xchacha20poly1305_init_push(key);
    this.pushState = push.state;
    this.pushHeader = push.header;
    this.localNonce = sodium.randombytes_buf(32);
    this.write(this.localNonce);
    this.on('close', () => { if (this.stage < 2) this.rejectReady(new Error('Secure session closed during authentication.')); });
  }

  read(data) {
    const incoming = new Uint8Array(data);
    const combined = new Uint8Array(this.buffer.length + incoming.length);
    combined.set(this.buffer);
    combined.set(incoming, this.buffer.length);
    this.buffer = combined;
    if (!this.pullState) {
      const headerLength = sodium.crypto_secretstream_xchacha20poly1305_HEADERBYTES;
      if (this.buffer.length < headerLength) return;
      this.pullState = sodium.crypto_secretstream_xchacha20poly1305_init_pull(this.buffer.slice(0, headerLength), this.key);
      this.buffer = this.buffer.slice(headerLength);
    }
    while (this.buffer.length >= 2) {
      const length = (this.buffer[0] << 8) | this.buffer[1];
      if (this.buffer.length < length + 2) return;
      const encrypted = this.buffer.slice(2, length + 2);
      this.buffer = this.buffer.slice(length + 2);
      const result = sodium.crypto_secretstream_xchacha20poly1305_pull(this.pullState, encrypted);
      if (!result) throw new Error('Focusrite Control 2 sent a record that failed authentication.');
      const message = result.message;
      if (this.stage === 0) {
        if (message.length !== 32) throw new Error('Invalid server session nonce.');
        this.stage = 1;
        this.write(message); // echo the server nonce
        continue;
      }
      if (this.stage === 1) {
        if (message.length !== 32 || !sodium.memcmp(message, this.localNonce)) throw new Error('Server did not confirm our nonce.');
        this.stage = 2;
        this.resolveReady();
        continue;
      }
      super.read(message.buffer.slice(message.byteOffset, message.byteOffset + message.byteLength));
    }
  }

  write(data) {
    const bytes = new Uint8Array(data);
    const parts = [];
    if (!this.sentHeader) { parts.push(this.pushHeader); this.sentHeader = true; }
    for (let offset = 0; offset < bytes.length; offset += RECORD_PLAINTEXT_LIMIT) {
      const encrypted = sodium.crypto_secretstream_xchacha20poly1305_push(this.pushState,
        bytes.subarray(offset, offset + RECORD_PLAINTEXT_LIMIT), null, sodium.crypto_secretstream_xchacha20poly1305_TAG_MESSAGE);
      parts.push(new Uint8Array([encrypted.length >> 8, encrypted.length & 0xff]), encrypted);
    }
    const frame = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
    let position = 0;
    for (const part of parts) { frame.set(part, position); position += part.length; }
    this.ws.send(frame);
    this.last_tx_time = this._now();
    this.tx_bytes += bytes.byteLength;
  }

  _now() { return performance.now(); }
}

export async function secureDevice(fc2, id) {
  await sodium.ready;
  // FC2 uses the client receive key (sharedRx) for both secretstream directions.
  const keys = sodium.crypto_kx_client_session_keys(id.publicKey, id.privateKey, sodium.from_hex(fc2.publicKey));
  const url = `ws://${fc2.host}:${fc2.securePort}/${id.publicKeyHex}`;
  // IMPORTANT: create the connection synchronously inside 'open'. FC2 sends its secretstream header and nonce right
  // after the upgrade; attaching the message handler later loses that first frame and the session fails.
  const conn = await new Promise((resolve, reject) => {
    const ws = new WebSocket(url, { origin: 'capacitor://localhost', perMessageDeflate: true });
    ws.once('error', reject);
    ws.once('unexpected-response', (_request, response) => reject(new Error(`Secure WebSocket upgrade returned HTTP ${response.statusCode}`)));
    ws.once('open', () => resolve(new SecureConnection(ws, { url }, keys.sharedRx)));
  });
  await conn.ready;
  const dev = new RemoteDevice(conn);
  dev.set_keepalive_interval(1);
  conn.flush();
  return { conn, dev };
}
