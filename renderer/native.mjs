// Trusted composition root. User composition code executes only in the sandboxed browser.
import {readFile,writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {executeNative} from './application/native-operation.mjs';
import {createHyperframesHost} from './infrastructure/hyperframes-host.mjs';

const root=fileURLToPath(new URL('..',import.meta.url));
const request=JSON.parse(await readFile('/work/request.json','utf8'));
const host=await createHyperframesHost(root);
const result=await executeNative(request,host);
await writeFile('/work/result.json',JSON.stringify(result));
console.log(JSON.stringify({ok:result.ok,operation:request.operation}));
