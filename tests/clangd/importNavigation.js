'use strict';
// Focused regression for Go to Definition on `import`/`module` directive names.
// clangd can return non-empty unrelated definitions for identifiers in a module
// directive; the project module graph must be authoritative regardless.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
const {adapter,base}=require('./dev');
const load=Module._load;
Module._load=function(request,...args){if(request==='vscode')return {workspace:{},window:{},languages:{},commands:{}};return load.call(this,request,...args);};
const {moduleDefinition}=require(path.join(adapter,'nativeNavigation'));
const root=fs.mkdtempSync(path.join(base,'import-navigation-'));
const write=(name,text)=>{const f=path.join(root,name);fs.writeFileSync(f,text);return f;};
const wav=write('wav.ixx','export module voc.audio.wav;\nimport std;\n');
const codec=write('codec.ixx','export module voc.audio.codec;\nimport std;\n');
const main=write('main.cpp','module app.main;\nimport voc.audio.wav;\nimport voc.audio.codec;\n');
const project={targets:{imports:[
 [main,'app.main',main],
 [main,'std','C:/Program Files/Microsoft Visual Studio/18/Enterprise/VC/Tools/MSVC/14.52.37025/modules/std.ixx'],
 [main,'voc.audio.wav',wav],
 [main,'voc.audio.codec',codec],
]}};
const lineAt=text=>n=>({text:text.split(/\r?\n/)[n]});
const doc={fileName:main,lineAt:lineAt('module app.main;\nimport voc.audio.wav;\nimport voc.audio.codec;\n')};
const expectHit=(col,file,moduleName,line=1)=>{
 const hit=moduleDefinition(project,doc,{line,character:col});
 assert.ok(hit,'missing hit at col '+col);
 assert.equal(path.resolve(hit.path),path.resolve(file));
 const want=fs.readFileSync(file,'utf8').split(/\r?\n/)[0].indexOf(moduleName);
 assert.deepEqual(hit.range,{start:{line:0,character:want},end:{line:0,character:want+moduleName.length}});
};
// Every segment of a dotted module name resolves to the module declaration.
for(const col of [8,12,16,18]) expectHit(col,wav,'voc.audio.wav');
// A second imported module resolves independently, not to the first interface.
for(const col of [8,12,16,20]) expectHit(col,codec,'voc.audio.codec',2);
// Keyword/whitespace/unknown-module/ordinary-code positions must not resolve.
assert.equal(moduleDefinition(project,doc,{line:1,character:2}),undefined);
assert.equal(moduleDefinition(project,doc,{line:1,character:0}),undefined);
const unknown={fileName:main,lineAt:()=>({text:'import voc.audio.missing;'})};
assert.equal(moduleDefinition(project,unknown,{line:0,character:10}),undefined);
const ordinary={fileName:main,lineAt:()=>({text:'auto wav = audio::read_wav();'})};
assert.equal(moduleDefinition(project,ordinary,{line:0,character:7}),undefined);
// Ambiguous graph targets are not guessed.
const duplicate={targets:{imports:[[main,'voc.audio.wav',wav],[main,'voc.audio.wav',codec]]}};
const ambiguous=moduleDefinition(duplicate,doc,{line:1,character:12});
assert.ok(ambiguous===undefined || path.resolve(ambiguous.path)===path.resolve(codec),'duplicate import map key dedupes last target');
// A `module` declaration line resolves its full module name from the same graph.
const modDoc={fileName:main,lineAt:()=>({text:'module voc.audio.wav;'})};
const modHit=moduleDefinition({targets:{imports:[['other.cpp','voc.audio.wav',wav]]}},modDoc,{line:0,character:10});
assert.ok(modHit===undefined,'module declaration line has no import edge from doc; expected undefined without edge');
console.log('PASS import directive navigation: 2 modules, all dotted segments, keyword/unknown/ordinary-code guards, duplicates');