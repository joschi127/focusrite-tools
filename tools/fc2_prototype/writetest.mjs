// Write test over FC2: set, read back, restore for a gain, a boolean and a routing switch.
import { discover, identity } from './common.mjs';
import { secureDevice } from './secure.mjs';
const fc2 = await discover(); const id = await identity();
const { conn, dev } = await secureDevice(fc2, id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
try {
  const map = await dev.get_role_map('/');
  const gain = map.get('Mixes/0/Channels/2/Gain'), inst = map.get('Inputs/1/Instrument'), route = map.get('Outputs/7/RoutedSource');
  const read = async () => ({ gain: (await gain.GetGain()).values[0], inst: (await inst.GetSetting()).values?.[0] ?? (await inst.GetSetting()), route: (await route.GetPosition()).values[0] });
  const before = await read(); console.log('vorher   ', before);
  await gain.SetGain(-10); await inst.SetSetting(true); await route.SetPosition(1); await sleep(1000);
  console.log('gesetzt  ', await read());
  await gain.SetGain(before.gain); await inst.SetSetting(before.inst); await route.SetPosition(before.route); await sleep(1000);
  console.log('zurück   ', await read());
} finally { try { dev.close(); } catch {} try { conn.close(); } catch {} }
