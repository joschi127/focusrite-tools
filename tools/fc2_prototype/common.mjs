// Shared helpers: FC2 discovery via mDNS, client name and identity (X25519 key pair, stored in identity.json).
import mdns from 'multicast-dns';
import { hostname } from 'node:os';
import sodium from 'libsodium-wrappers';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
// Same rule as tools/switcher/focusrite_client.py: focusrite-tools-<computer name, lowercase a-z0-9, max. 15>
export const CLIENT_NAME = `focusrite-tools-${hostname().split('.')[0].toLowerCase().replace(/[^a-z0-9]/g, '').slice(0, 15) || 'unknown'}`;
const ID_FILE = new URL('./identity.json', import.meta.url);

export function discover(timeoutMs = 4000) {
  return new Promise((resolve, reject) => {
    const m = mdns(); const info = {};
    m.on('response', (r) => {
      for (const a of [...r.answers, ...r.additionals]) {
        if (a.type === 'SRV' && a.name.includes('_ocaws')) { info.onboardingPort = a.data.port; info.target = a.data.target; }
        if (a.type === 'TXT' && a.name.includes('_ocaws')) for (const b of a.data) { const [k, v] = b.toString().split('='); info[k] = v; }
        if (a.type === 'A' && info.target && a.name === info.target) info.host = a.data;
      }
      if (info.host && info.publicKey && info.onboardingPort) { m.destroy(); resolve(info); }
    });
    m.query({ questions: [{ name: '_ocaws._tcp.local', type: 'PTR' }] });
    setTimeout(() => { m.destroy(); reject(new Error('FC2 not found via mDNS')); }, timeoutMs);
  });
}

export async function identity() {
  await sodium.ready;
  if (!existsSync(ID_FILE)) {
    const kp = sodium.crypto_kx_keypair();
    writeFileSync(ID_FILE, JSON.stringify({ publicKeyHex: sodium.to_hex(kp.publicKey), privateKeyHex: sodium.to_hex(kp.privateKey) }), { mode: 0o600 });
  }
  const r = JSON.parse(readFileSync(ID_FILE, 'utf8'));
  return { publicKey: sodium.from_hex(r.publicKeyHex), privateKey: sodium.from_hex(r.privateKeyHex), publicKeyHex: r.publicKeyHex };
}
