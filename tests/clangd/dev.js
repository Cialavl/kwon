'use strict';
// Only the script harness imports this module. Never resolve the installed extension.
const fs=require('node:fs');
const path=require('node:path');
const dev=path.resolve(__dirname,'../../build/dev');
const base=path.join(dev,'native/p3');
const adapter=path.resolve(__dirname,'../../mkvoc_type_probe/vscode');
const exe=path.join(dev,'native/clangd/bin/clangd-dev.exe');

// Limit these overrides to this test process and its children.
for (const [name,dir] of Object.entries({
    TEMP:'tmp',TMP:'tmp',TMPDIR:'tmp',LOCALAPPDATA:'local',APPDATA:'roaming',
    XDG_CACHE_HOME:'cache',XDG_CONFIG_HOME:'config'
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
module.exports={adapter,exe,base,dev,nativeChecks};
