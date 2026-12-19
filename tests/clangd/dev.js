'use strict';
// Only the script harness imports this module. Never resolve the installed extension.
const fs=require('node:fs');
const path=require('node:path');
const dev=path.resolve(__dirname,'../../build/dev');
const base=path.join(dev,'native/p3');
const adapter=path.resolve(__dirname,'../../extension');
const exe=path.join(dev,'native/clangd/bin/clangd-dev.exe');

// Limit these overrides to this test process and its children.
process.env.KWON_DEV_ROOT=dev;
for (const [name,dir] of Object.entries({
    TEMP:'tmp',TMP:'tmp',TMPDIR:'tmp',LOCALAPPDATA:'local',APPDATA:'roaming',
    XDG_CACHE_HOME:'cache',XDG_CONFIG_HOME:'config',CLANG_MODULE_CACHE_PATH:'implicit-modules'
})) {
    process.env[name]=path.join(dev,dir);
    fs.mkdirSync(process.env[name],{recursive:true});
}
fs.mkdirSync(base,{recursive:true});
// Old plans called the declaration request "definition". Preserve the two
// asserted locations and also check native F12 on the same call. New plans
// already have explicit declaration queries.
function nativeChecks(plan){
    const site=q=>JSON.stringify([q.file,q.at.line,q.at.character,q.word]);
    const bodies=new Map(plan.filter(q=>q.op==='implementation').map(q=>[site(q),q.expected]));
    const declarations=new Set(plan.filter(q=>q.op==='declaration').map(site));
    return plan.flatMap(q=>{
        const target=bodies.get(site(q));
        if(q.op!=='definition'||!target||declarations.has(site(q))) return [q];
        return [{...q,op:'declaration'},{...q,expected:target}];
    });
}
// Keep the selected compilation commands and every module they import.
// Never replace the CDB path or change the producer's compiler arguments.
function selectCommands(project,files) {
    const key=file=>path.resolve(file).toLowerCase();
    const selected=new Set(files.map(key));
    for(const id of selected)
        for(const [from,,to] of project.targets.imports)
            if(from && to && key(from)===id) selected.add(key(to));
    const commands=project.commands.filter(c=>selected.has(key(c.file)));
    const found=new Set(commands.map(c=>key(c.file)));
    for(const file of selected)
        if(!found.has(file)) throw Error('missing command for '+file);
    if(!commands.length || commands.length===project.commands.length)
        throw Error('expected a non-empty subset of the compilation database');
    return commands;
}
module.exports={adapter,exe,base,dev,nativeChecks,selectCommands};
