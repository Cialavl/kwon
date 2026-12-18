'use strict';
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'kwon-latency-self-'));
try{
 const log=path.join(dir,'1-Kwon C++.log');
 fs.writeFileSync(log,['I[00:00:00.000] --> reply:textDocument/documentSymbol(999) 1234 ms','I[00:00:00.001] --> reply:textDocument/documentSymbol(998) 42 ms, error: Task was cancelled.','I[00:00:00.002] --> reply:textDocument/hover(777) 3 ms','I[00:00:00.003] --> reply:textDocument/hover(776) 7 ms'].join('\n'));
 const r=cp.spawnSync(process.execPath,[path.join(__dirname,'latencyAudit.js'),log],{encoding:'utf8'});
 assert.equal(r.status,0,r.stderr);
 const o=JSON.parse(r.stdout);
 assert.equal(o.methods.documentSymbol.total,2);
 assert.equal(o.methods.documentSymbol.ok,1);
 assert.equal(o.methods.documentSymbol.cancelled,1);
 assert.equal(o.methods.documentSymbol.medianMs,1234,'duration must come from reply field, not id 999');
 assert.equal(o.methods.documentSymbol.maxOkMs,1234);
 assert.equal(o.methods.hover.total,2);
 assert.equal(o.methods.hover.medianMs,3,'nearest-rank P50 picks the lower sample for two values');
 console.log('PASS latencyAudit parser self-test: captures duration not request id');
}finally{fs.rmSync(dir,{recursive:true,force:true});}
