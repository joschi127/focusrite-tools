// Read-only: find Focusrite Control 2 via mDNS (_ocaws._tcp) and print host, ports and public key.
import { discover } from './common.mjs';
console.log(await discover());
