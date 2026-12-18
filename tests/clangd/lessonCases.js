'use strict';
// Independent expected locations from the sample sources, the matched SDK,
// and its corresponding producer commands. No clangd results feed this list.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const sources=new Map();
function source(file) {
    if (!sources.has(file)) {
        const text=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'');
        // Preserve UTF-16 offsets while ignoring user-facing strings and comments.
        sources.set(file,text.replace(/\/\/[^\r\n]*|"(?:\\.|[^"\\\r\n])*"/g,s=>' '.repeat(s.length)));
    }
    return sources.get(file);
}

function spot(file,match,word) {
    assert.ok(match,word+' missing in '+file);
    const tokens=[...match[0].matchAll(new RegExp('\\b'+word+'\\b','g'))];
    assert.equal(tokens.length,1,'ambiguous test anchor for '+word+' in '+file);
    const offset=tokens[0].index;
    const prefix=source(file).slice(0,match.index+offset);
    const line=prefix.split('\n').length-1,character=prefix.length-prefix.lastIndexOf('\n')-1;
    return {file,range:{start:{line,character},end:{line,character:character+word.length}}};
}

function casesFor(lesson,project,dep) {
    const cases=[],seen=new Set();
    const {files}=lesson;
    const sdk=name=>dep.pairs.find(([f])=>path.basename(f)===name)[0];
    const builder=sdk('builder.cppm'),engine=sdk('engine.cppm');
    const registry=project.commands.find(c=>path.basename(c.file)==='window_registry.cpp').file;
    function add(file,match,word,target,anchor,op='definition') {
        const at=spot(file,match,word).range.start;
        const id=JSON.stringify([file,at,op]);
        if (seen.has(id)) return;
        seen.add(id);
        // Query from inside the name, then require the entire destination token.
        at.character+=Math.floor(word.length/2);
        cases.push({file,at,word,op,expected:spot(target,source(target).match(anchor),word)});
    }
    const main=files.find(f=>path.basename(f)==='main.cpp');
    const run=source(main).match(/Mk::engine\(\)\.run\(/);
    add(main,run,'run',engine,/\bint run\(/,'declaration');
    add(main,run,'run',registry,/\bint EngineCore::run\(/);
    add(main,run,'run',registry,/\bint EngineCore::run\(/,'implementation');
    add(main,run,'engine',engine,/EngineCore& engine\(\);/,'declaration');
    add(main,run,'engine',registry,/EngineCore& engine\(\) \{/);
    add(main,run,'engine',registry,/EngineCore& engine\(\) \{/,'implementation');

    // A type in another lesson with the same spelling is an incorrect result.
    // Include the module-defined window aliases used by lessons 43, 46 and 47.
    for (const m of source(main).matchAll(/Mk::Window<(\w+)>|\b(CounterWindow|WorkbenchWindow)\s+(?=\w)/g)) {
        const name=m[1]||m[2];
        const decl=new RegExp(m[1]?'\\bstruct '+name+'\\b':'\\busing '+name+'\\s*=');
        const file=files.find(f=>decl.test(source(f)));
        assert.ok(file,'missing window type '+name);
        add(main,m,name,file,decl);
    }
    // The body also contains "show". Match the declaration token only.
    const show=/\bvoid show(?=\(\) const \{ ref_\.show\(\);)/;
    for (const m of source(main).matchAll(/(?:Mk::Window<\w+>|(?:Counter|Workbench)Window)\s+(\w+)/g)) {
        const call=source(main).match(new RegExp('\\b'+m[1]+'\\.show\\('));
        if (call) add(main,call,'show',engine,show);
    }
    if (lesson.target==='lesson60') {
        for (const call of source(main).matchAll(/\b[ab]->show\(/g)) add(main,call,'show',engine,show);
    }

    // Probe each different builder used in each translation unit, once.
    const builders=['column','row','label','button','inputText','inputTextString','progressBar',
        'fragment','component','pageBook','page','pageGroup','overlay','grid','wrap','card',
        'scroll','drawWith','customWidget','separator','tabBar'];
    for (const file of files) {
        const code=source(file);
        for (const word of builders) {
            const call=code.match(new RegExp('(?<![.\\w])'+word+'\\s*(?:<\\d+>)?\\('));
            if (call) add(file,call,word,builder,new RegExp('\\bauto '+word+'\\('));
        }
    }

    // Check calls through imported namespace functions and references to
    // exported data types against this target's source tree.
    for (const target of files.filter(f=>f.endsWith('.cppm'))) {
        const code=source(target);
        const ns=code.match(/\bexport namespace (\w+)\s*\{/);
        for (const file of files) {
            if (target===file) continue;
            const caller=source(file);
            if (ns && /\bauto layout\(/.test(code)) {
                const match=caller.match(new RegExp('\\b'+ns[1]+'::layout\\('));
                if (match) add(file,match,'layout',target,/\bauto layout\(/);
            }
            for (const m of code.matchAll(/(?:\bexport struct |^\s*struct )([A-Z]\w*)\s*\{/gm)) {
                const word=m[1];
                const match=caller.match(new RegExp('\\b'+word+'\\b'));
                if (match) add(file,match,word,target,new RegExp('\\bstruct '+word+'\\b'));
            }
            for (const m of code.matchAll(/\b(?:export auto actions|auto (?:toolbar|library|scope|selection|timeline|inspector|body|footer|history|workspace)|inline (?:std::jthread analyse|float sample))\(/g)) {
                const word=m[0].match(/(\w+)\($/)[1];
                const args=ns?.[1]==='DeskUI' ? '\\(\\)' : '\\(';
                const match=caller.match(new RegExp('(?<![.\\w])'+word+args));
                if (match) add(file,match,word,target,new RegExp('\\b'+word+'\\('));
            }
        }
    }

    // Split module implementations: test both declaration -> body and the
    // reverse direction. Only use non-overloaded functions for this rule.
    for (const impl of files.filter(f=>f!==main && f.endsWith('.cpp'))) {
        for (const m of source(impl).matchAll(/\bvoid (\w+)::(\w+)\(/g)) {
            const [,owner,word]=m;
            const target=files.find(f=>new RegExp('\\bstruct '+owner+'\\b').test(source(f)));
            assert.ok(target,owner);
            const declarations=[...source(target).matchAll(new RegExp('\\bvoid '+word+'\\(','g'))];
            if (declarations.length!==1) continue;
            add(impl,m,word,target,new RegExp('\\bvoid '+word+'\\('));
            add(target,declarations[0],word,impl,new RegExp('\\bvoid '+owner+'::'+word+'\\('),'implementation');
        }
    }

    // These data-only units have no UI calls. Check a field reference or a
    // type alias from the exact toolchain referenced by this source's command.
    for (const file of files) {
        const code=source(file);
        for (const [word,from,to] of [
            ['value',/\+\+value\b/,/int64_t value\b/],
            ['status',/^\s*status\s*=/m,/\bstring status\b/],
            ['gain',/:\s*gain;/,/\bfloat gain\b/],
            ['Settings',/\bSettings settings\b/,/\bstruct Settings\b/],
            ['phase',/sin\(phase\b/,/double phase\b/]
        ]) {
            if (!to.test(code)) continue;
            const hit=code.match(from);
            if (hit) add(file,hit,word,file,to);
        }
        if (lesson.target==='lesson60' && path.basename(file)==='messages.cppm') {
            const command=project.commands.find(c=>c.file===file);
            const compiler=command.arguments?.[0] || command.command.match(/^"([^"]+)"/)[1];
            const header=path.resolve(path.dirname(compiler),'../../../include/xstring');
            add(file,code.match(/std::string\b/),'string',header,/\busing string\s*=\s*basic_string<char,/);
        }
    }
    return cases;
}
module.exports={casesFor};
