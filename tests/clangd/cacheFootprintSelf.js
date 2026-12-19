'use strict';
// Pure filesystem self-test for cache retention helpers (no clangd process).
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {stableResourceDir,maintainCaches,pruneCacheFiles}=require(path.join(__dirname,'../../extension/clangd.js'));
const root=fs.mkdtempSync(path.join(os.tmpdir(),'kwon-cache-self-'));
const old=(p,days)=>{const t=new Date(Date.now()-days*86400000);fs.utimesSync(p,t,t);};
try {
  // Resource headers: new cache is a junction, not a per-project 7.5 MB copy.
  const bin=path.join(root,'native/bin'); fs.mkdirSync(bin,{recursive:true});
  const include=path.join(root,'native/lib/clang/23/include'); fs.mkdirSync(include,{recursive:true});
  fs.writeFileSync(path.join(include,'stdfloat'),'v1');
  const exe=path.join(bin,'clangd.exe'); fs.writeFileSync(exe,'');
  const project=path.join(root,'project'); fs.mkdirSync(project);
  const rd=stableResourceDir(exe,project);
  assert.equal(rd,path.join(project,'.kwon/toolchain/clang/23-p1467'));
  assert.ok(fs.lstatSync(rd).isSymbolicLink(),'resource dir should be a directory junction');
  assert.equal(fs.readFileSync(path.join(rd,'include/stdfloat'),'utf8'),'v1');
  assert.equal(stableResourceDir(exe,project),rd);
  // Bounded result cache: old and over-budget files are removed, newest kept.
  const base=path.join(project,'.kwon'); const cache=path.join(base,'client-outline'); fs.mkdirSync(cache,{recursive:true});
  for (const [n,size,days] of [['old.json',10,20],['keep1.json',40,1],['keep2.json',40,2]]) { const p=path.join(cache,n); fs.writeFileSync(p,Buffer.alloc(size)); old(p,days); }
  let r=pruneCacheFiles(cache,{maxAgeMs:14*86400000,maxBytes:50});
  assert.equal(r.removed,2); assert.ok(fs.existsSync(path.join(cache,'keep1.json'))); assert.ok(!fs.existsSync(path.join(cache,'keep2.json')) && !fs.existsSync(path.join(cache,'old.json')));
  // PCH and module artifact maintenance.
  const pch=path.join(base,'pch'); fs.mkdirSync(pch,{recursive:true}); const oldPch=path.join(pch,'kwon-pch-old'); fs.mkdirSync(oldPch); fs.writeFileSync(path.join(oldPch,'a.pch'),'x'); old(oldPch,8);
  const modules=path.join(base,'modules/module-X/H'); fs.mkdirSync(modules,{recursive:true});
  const stable=path.join(modules,'M.pcm'), stamp=path.join(modules,'M-20260101-000000-000000.pcm'), tmp=path.join(modules,'M.pcm.tmp-1');
  for (const p of [stable,stamp,tmp]) { fs.writeFileSync(p,'x'); old(p,2); }
  const recentCopy=path.join(modules,'M-20261219-180000-000000.pcm'); fs.writeFileSync(recentCopy,'x');
  const recentTmp=path.join(modules,'M.pcm.tmp-recent'); fs.writeFileSync(recentTmp,'x');
  r=maintainCaches(project);
  const expectRecentRemoved=process.platform==='win32'?1:0;
  assert.equal(r.removed,3+expectRecentRemoved); assert.ok(!fs.existsSync(oldPch)); assert.ok(fs.existsSync(stable)); assert.ok(!fs.existsSync(stamp) && !fs.existsSync(tmp));
  assert.equal(fs.existsSync(recentCopy),process.platform!=='win32'); assert.ok(fs.existsSync(recentTmp));
  console.log('PASS cache footprint self-test: junction resource dir, bounded result cache, PCH/module orphan pruning');
} finally { fs.rmSync(root,{recursive:true,force:true}); }