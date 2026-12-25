// Read-only: dump the FC2 AES70 object tree (role path, class, object number, current values) to tree.txt.
import { writeFileSync } from 'node:fs';
import { discover, identity } from './common.mjs';
import { secureDevice } from './secure.mjs';

const GETTERS = ['GetGain', 'GetState', 'GetPositionNames', 'GetPosition', 'GetSetting', 'GetString', 'GetReading', 'GetEnabled'];
const fc2 = await discover();
const id = await identity();
const { conn, dev } = await secureDevice(fc2, id);
const lines = [];
const json = (value) => JSON.stringify(value, (_key, x) => (typeof x === 'bigint' ? x.toString() : x));

// aes70 returns nested arrays: [obj, [children of obj], obj, ...]
async function walk(nodes, path) {
  for (let i = 0; i < nodes.length; i++) {
    const node = nodes[i];
    if (Array.isArray(node)) continue;
    let role = '?';
    try { role = await node.GetRole(); } catch {}
    const rolePath = path ? `${path}/${role}` : role;
    const values = [];
    for (const getter of GETTERS) {
      if (typeof node[getter] !== 'function') continue;
      try { values.push(`${getter.slice(3)}=${json(await node[getter]())}`); } catch {}
    }
    lines.push(`${rolePath}  [${node.ClassName} ono=${node.ObjectNumber}] ${values.join(' ')}`);
    if (Array.isArray(nodes[i + 1])) await walk(nodes[i + 1], rolePath);
  }
}

try {
  await walk(await dev.get_device_tree(), '');
  writeFileSync(new URL('./tree.txt', import.meta.url), lines.join('\n') + '\n');
  console.log('objects:', lines.length, '-> tree.txt');
} finally {
  try { dev.close(); } catch {}
  try { conn.close(); } catch {}
}
