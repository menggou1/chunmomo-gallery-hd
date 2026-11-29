import { build } from 'esbuild';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
const [repo, output] = process.argv.slice(2);
if (!repo || !output) throw new Error('usage: node tests/prepare_reference.mjs <read-only legacy repo> <new output>');
const sha = execFileSync('git', ['-C',repo,'rev-parse','HEAD'],{encoding:'utf8'}).trim();
if (sha !== 'fae388cf00548cdc9e091e943cb34f2a6bda25a0') throw new Error('legacy reference changed; review and pin explicitly');
await mkdir(output); // Never overwrite evidence.
const source = path.join(output,'source');
for (const file of ['src/main.ts','src/ui.ts','src/data.ts','src/storage.ts','src/style.css','schemas/albums.schema.json','schemas/album.schema.json']) {
  const target=path.join(source,file); await mkdir(path.dirname(target),{recursive:true});
  const contents=execFileSync('git',['-C',repo,'show',`${sha}:${file}`],{maxBuffer:10*1024*1024});
  await writeFile(target,contents);
}
await build({entryPoints:[path.join(source,'src/main.ts')],outfile:path.join(output,'reference.js'),bundle:true,format:'esm',define:{'import.meta.env.BASE_URL':'"./"','import.meta.env.MODE':'"production"'}});
const html=execFileSync('git',['-C',repo,'show',`${sha}:index.html`],{encoding:'utf8'}).replace('<script type="module" src="/src/main.ts"></script>','<link rel="stylesheet" href="./reference.css" /><script type="module" src="./reference.js"></script>');
await writeFile(path.join(output,'index.html'),html);
const catalog=JSON.parse(execFileSync('git',['-C',repo,'show',`${sha}:public/data/albums.json`],{maxBuffer:10*1024*1024,encoding:'utf8'}));
catalog.albums=catalog.albums.filter(a=>['001','002'].includes(a.id));
await mkdir(path.join(output,'data/albums'),{recursive:true});
await writeFile(path.join(output,'data/albums.json'),JSON.stringify(catalog));
for (const id of ['001','002']) {
 const album=execFileSync('git',['-C',repo,'show',`${sha}:public/data/albums/${id}.json`]);
 await writeFile(path.join(output,`data/albums/${id}.json`),album);
}
await writeFile(path.join(output,'reference-source.json'),JSON.stringify({repository:'menggou1/chunmomo-gallery',sha,selection:'actual albums 001 and 002; unchanged metadata and asset URLs'},null,2));
console.log(JSON.stringify({reference:sha,albums:catalog.albums.length}));
