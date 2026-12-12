// R5.2 local native Assets-only test; unknown scriptless harness compatibility.
// Unknown: installed Wrangler version / harness availability; no installs or deployment.
// Use an already installed compatible Wrangler under worker/node_modules.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdtemp, mkdir, readFile, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';
import {createHash} from 'node:crypto';
const req=createRequire(new URL('../worker/package.json',import.meta.url));
let harness;
try {
  ({createTestHarness:harness}=await import(pathToFileURL(req.resolve('wrangler')).href));
} catch(error) {
  if(error.code==='MODULE_NOT_FOUND'||error.code==='ERR_MODULE_NOT_FOUND') {
    console.log(JSON.stringify({workerd:'BLOCKED',reason:'Wrangler not installed locally'}));process.exit(77);
  }
  throw error;
}
if(typeof harness!=='function') {console.log(JSON.stringify({workerd:'BLOCKED',reason:'createTestHarness unavailable in installed Wrangler'}));process.exit(77);}
const directory=await mkdtemp(join(tmpdir(),'rss-workerd-'));
let server;
try {
  const assets=join(directory,'dist'),reader=join(assets,'reader');
  await mkdir(join(reader,'feeds/rss'),{recursive:true});await mkdir(join(reader,'feeds/atom'),{recursive:true});
  await writeFile(join(reader,'index.html'),'<title>Reader fixture</title>');
  await writeFile(join(reader,'index.json'),JSON.stringify({schema_version:1,snapshot_id:'synthetic',feeds:[]}));
  const rssRoute='/example/topic',atomRoute='/example/news?format=atom';
  const id=route=>createHash('sha256').update('v1\n'+route).digest('hex');
  await writeFile(join(reader,'feeds/rss',id(rssRoute)+'.xml'),'<rss version="2.0"><channel><title>Fixture</title></channel></rss>');
  await writeFile(join(reader,'feeds/atom',id(atomRoute)+'.xml'),'<feed xmlns="http://www.w3.org/2005/Atom"><title>Fixture</title></feed>');
  await writeFile(join(assets,'_headers'),'/*\n  X-Content-Type-Options: nosniff\n  Cache-Control: private, no-store\n/reader/feeds/rss/*\n  Content-Type: application/rss+xml; charset=utf-8\n/reader/feeds/atom/*\n  Content-Type: application/atom+xml; charset=utf-8\n');
  const config=join(directory,'wrangler.json');
  const candidate=JSON.parse(await readFile(new URL('../worker/wrangler.jsonc',import.meta.url),'utf8'));
  assert.equal(candidate.main,undefined);assert.equal(candidate.assets.binding,undefined);assert.equal(candidate.assets.run_worker_first,undefined);
  candidate.name='rss-gateway-local-fixture';candidate.assets.directory=assets;
  await writeFile(config,JSON.stringify(candidate));
  server=harness({workers:[{configPath:config}]});const listening=await server.listen();
  const get=(path,init)=>fetch(new URL(path,listening.url),init);
  const checks=[];
  let response=await get('/reader/');assert.equal(response.status,200);assert.match(await response.text(),/Reader fixture/);checks.push('native Reader assets');
  response=await get('/reader/index.json');assert.equal(response.status,200);assert.equal((await response.json()).schema_version,1);checks.push('native index');
  response=await get('/reader/missing.json');assert.equal(response.status,404);checks.push('missing JSON 404');
  for(const [route,format] of [[rssRoute,'rss'],[atomRoute,'atom']]) {
    const path='/reader/feeds/'+format+'/'+id(route)+'.xml';
    response=await get(path);assert.equal(response.status,200);assert.match(response.headers.get('Content-Type'),new RegExp('application/'+format+'\\+xml'));const etag=response.headers.get('ETag');assert.ok(etag);await response.text();checks.push(format+' GET');
    response=await get(path,{method:'HEAD'});assert.equal(response.status,200);assert.equal(await response.text(),'');checks.push(format+' HEAD');
    response=await get(path,{headers:{'If-None-Match':etag}});assert.equal(response.status,304);assert.equal(await response.text(),'');checks.push(format+' ETag 304');
  }
  response=await get('/reader/feeds/rss/missing.xml');assert.equal(response.status,404);checks.push('missing XML 404');
  response=await get('/ghactions-rss'+rssRoute);assert.equal(response.status,404);checks.push('removed legacy route 404');
  console.log(JSON.stringify({workerd:'PASS',checks}));
} finally {if(server)await server.close();await rm(directory,{recursive:true,force:true});}
