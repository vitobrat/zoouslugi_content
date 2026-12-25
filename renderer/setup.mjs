import { install, Browser, detectBrowserPlatform } from '@puppeteer/browsers';
import { mkdir, writeFile, readdir } from 'node:fs/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
const root = fileURLToPath(new URL('..',import.meta.url));
const exec = promisify(execFile);
const runtime = path.join(root,'.runtime');
await mkdir(runtime,{recursive:true});
// Mount only dependencies of the installed CLI into the author's offline shell.
const query = await exec('npm', ['query', '#hyperframes, #hyperframes *'], {cwd:root, maxBuffer:4*1024*1024});
const packages = JSON.parse(query.stdout).map(pkg => pkg.location)
  .filter(location => /^node_modules\/(?:@[^/]+\/)?[^/]+$/.test(location));
if (!packages.includes('node_modules/hyperframes')) throw new Error('HyperFrames CLI is missing');
await writeFile(path.join(runtime,'hyperframes-packages.json'), JSON.stringify(packages.sort()));
process.env.PATH = [path.join(runtime,'unzip','usr','bin'),path.join(runtime,'bubblewrap','usr','bin'),process.env.PATH].join(path.delimiter);
// User-local Debian/Ubuntu dependencies; no sudo or system modification.
for (const [command,pkg,folder] of [['unzip','unzip','unzip'],['bwrap','bubblewrap','bubblewrap']]) {
  try { await exec(command,['--version']); }
  catch {
    await exec('apt-get',['download',pkg],{cwd:runtime});
    const deb = (await readdir(runtime)).find(name=>name.startsWith(pkg+'_')&&name.endsWith('.deb'));
    if (!deb) throw new Error(`Не найден пакет ${pkg}`);
    await exec('dpkg-deb',['-x',path.join(runtime,deb),path.join(runtime,folder)]);
  }
}
const cacheDir = path.join(root,'.runtime','browser');
const platform = detectBrowserPlatform();
if (!platform) throw new Error('Неподдерживаемая платформа Chromium');
const buildId = '155.0.8059.84';
const installed = await install({browser:Browser.CHROME,buildId,cacheDir,platform});
await mkdir(path.join(root,'.runtime'),{recursive:true});
await writeFile(path.join(root,'.runtime','browser.json'),JSON.stringify({buildId,relativePath:path.relative(root,installed.executablePath)}));
console.log(`Chromium ${buildId} установлен. FFmpeg/FFprobe закреплены в npm lock.`);
