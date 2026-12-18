'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {adapter,exe:executable,base}=require('./dev');
const {Clangd} = require(path.join(adapter,'clangd'));
const {loadProject} = require(path.join(adapter,'project'));
const log = text=>process.stderr.write(text);
const command = file=>({file,directory:path.dirname(file),
    arguments:['clang++','-xc++','-std=c++23','-ferror-limit=0',file]});

async function replay() {
    const root = fs.mkdtempSync(path.join(base,'navigation-'));
    const fixture = path.resolve('tests/protocol/fixture');
    for (const file of ['caller.cpp','api.hpp'])
        fs.copyFileSync(path.join(fixture,file),path.join(root,file));
    const cases = JSON.parse(fs.readFileSync(0,'utf8').replaceAll(
        JSON.stringify(fixture).slice(1,-1),JSON.stringify(root).slice(1,-1)));
    const server = new Clangd(executable,{root,directory:root,variant:'',
        commands:[command(path.join(root,'caller.cpp'))]},log);
    let passed = 0;
    try {
        await server.ready;
        for (const [name,r,expected] of cases.flat()) {
            for (const file of r.closed) server.close(file);
            for (const f of r.files) server.update(f.path,f.version,f.text);
            let actual;
            try {
                actual = {value:await server.navigate(r.op,r.path,r.version,
                    {line:r.line,character:r.character})};
            } catch (e) {actual = {error:e.message};}
            try {assert.deepEqual(actual,expected); ++passed;}
            catch {console.log(JSON.stringify({name,expected,actual}));}
        }
        console.log('clangd navigation',passed,'/',cases.flat().length);
        assert.equal(passed,cases.flat().length);
    } finally {server.dispose();}
}

async function mkui(folder) {
    const root = path.resolve(folder);
    const directory = path.join(base,'mkui');
    fs.mkdirSync(directory,{recursive:true});
    const modules = path.join(root,'modules');
    const caller = path.join(modules,'engine.cppm');
    const target = path.join(modules,'window.cppm');
    const impl = path.join(root,'src','window_impl.cpp');
    const files = new Set([impl]);
    function visit(file) {
        files.add(file);
        for (const [,part] of fs.readFileSync(file,'utf8').matchAll(/^\s*(?:export )?import :(\w+);/gm)) {
            const dep = path.join(modules,part+'.cppm');
            if (!files.has(dep)) visit(dep);
        }
    }
    visit(caller);
    visit(impl);
    let commands = Array.from(files,command);
    if (process.argv[3]) {
        const project=await loadProject(root,{buildDirectory:path.resolve(process.argv[3]),target:'imgui_mk'});
        commands = project.commands.filter(c=>files.has(c.file));
        assert.equal(commands.length,files.size);
    }
    const server = new Clangd(executable,{root,directory,variant:process.argv[3]?'msvc':'',
        modules:true,commands},log);
    const text = fs.readFileSync(caller,'utf8');
    const results = [];
    try {
        await server.ready;
        server.update(caller,1,text);
        await server.request('sync',null);
        const {calls,declaration,definition}=require('./transition').transition(caller,target,impl);
        for (const call of calls) {
            for (const [op,file,start] of [['declaration',target,declaration],['definition',impl,definition],['implementation',impl,definition]]) {
                const line=call.line;
                const result = await server.navigate(op,caller,1,{line,character:call.character+5});
                console.log(line+1,op,JSON.stringify(result));
                results.push([result,[{path:file,range:{start,
                    end:{line:start.line,character:start.character+'transition'.length}}}]]);
            }
        }
        for (const [actual,expected] of results) assert.deepEqual(actual,expected);
    } finally {server.dispose();}
}

(process.argv[2] ? mkui(process.argv[2]) : replay()).catch(e=>{console.error(e);process.exitCode=1;});
