'use strict';
// P1949R7 C++23 identifier syntax probes: NFC and UAX31 default identifiers.
const {spawnSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {base,dev}=require('./dev');
const failedProcess=require('./frontendProcess');
const clang=process.env.KWON_CLANGXX || path.join(dev,'native/clangd/bin/clang.exe');
if(!fs.existsSync(clang)) throw new Error('missing clang: '+clang);
const dir=path.join(base,'p1949'); fs.mkdirSync(dir,{recursive:true});
let failed=0;
function run(name,source,ok,expectText){
  const file=path.join(dir,name+'.cpp'); fs.writeFileSync(file,source);
  const r=spawnSync(clang,['-std=c++23','-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  if(failedProcess(r)||(r.status===0)!==ok||(expectText&&!out.includes(expectText))){
    console.error('FAIL',name,r.status,expectText||'',out.slice(0,1000));++failed;
  } else console.log('PASS',name);
}
run('p1949-nfc-and-xid-start',[
  'int \u00e9 = 1;',
  'int \u03b1 = 3;',
  'int \u53d8\u91cf = 4;',
  'int \\u00E9x = 5;',
  'int a\u00b7b = 6;',
].join('\n'),true);
run('p1949-non-nfc-rejected','int e\u0301 = 1;\n',false,'identifier is not in Unicode normalization form C (NFC)');
run('p1949-combining-start-rejected','int \u0301x = 1;\n',false,'not allowed at the start of an identifier');
run('p1949-middle-dot-start-rejected','int \u00b7x = 1;\n',false,'not allowed at the start of an identifier');
run('p1949-emoji-rejected','int '+String.fromCodePoint(0x1F600)+' = 1;\n',false,'unexpected character <U+1F600>');
if(failed) process.exit(1);
console.log('PASS P1949 identifier syntax probes (5)');
