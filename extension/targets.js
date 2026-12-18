'use strict';
const path=require('node:path');
const {key,drive}=require('./clangd');
const {entries,read,responses,within}=require('./cmake');

// The File API distinguishes link/usage relationships from mere build
// ordering. Never execute cmake or modify a project's query/reply directory.
async function loadModel(directory,configuration,signal) {
    const reply=path.join(directory,'.cmake','api','v1','reply');
    const index=(await entries(reply)).map(e=>e.name).filter(n=>/^index-.*\.json$/.test(n)).sort().at(-1);
    if (!index) return;
    const json=async name=>{
        if (path.basename(name)!==name) throw new Error('invalid CMake reply path');
        return JSON.parse(await read(path.join(reply,name),signal));
    };
    const ref=(await json(index)).objects.find(o=>o.kind==='codemodel' && o.version.major===2);
    if (!ref) return;
    const model=await json(ref.jsonFile);
    if (key(model.paths.build)!==key(directory)) return;
    const cfg=model.configurations.find(c=>c.name.toLowerCase()===configuration?.toLowerCase()) ||
        (model.configurations.length===1 && model.configurations[0]);
    if (!cfg) return;
    const byID=new Map(),byName=new Map(),byFile=new Map();
    for (const item of [...cfg.targets,...(cfg.abstractTargets||[])]) {
        const t=await json(item.jsonFile);
        const links=[t.linkLibraries,t.interfaceLinkLibraries,t.compileDependencies,t.interfaceCompileDependencies];
        // Older codemodel versions have only the combined dependency list.
        const edges=ref.version.minor>=9 ? links.flatMap(a=>a||[]) : t.dependencies||[];
        const node={id:t.id,name:t.name,type:t.type,edges:new Set(edges.map(e=>e.id).filter(Boolean)),headers:[]};
        byID.set(t.id,node);
        byName.set(t.name,node);
        for (const src of t.sources||[]) {
            const file=drive(path.resolve(model.paths.source,src.path));
            if (/\.(?:hh?|hpp|hxx|inc|inl|ipp|tpp)$/i.test(file)) node.headers.push(file);
            if (!byFile.has(key(file))) byFile.set(key(file),[]);
            byFile.get(key(file)).push(node);
        }
    }
    return {byID,byName,byFile,root:model.paths.source,configuration:cfg.name};
}

function linkedTargets(model,name) {
    const names=new Set([name]);
    if (!model) return names;
    const ids=new Set([model.byName.get(name)?.id]);
    for (const id of ids) {
        const node=model.byID.get(id);
        if (!node) continue;
        names.add(node.name);
        for (const next of node.edges) {
            const type=model.byID.get(next)?.type;
            if (type && type!=='UTILITY' && type!=='EXECUTABLE') ids.add(next);
        }
    }
    return names;
}

// All groups refer to the same project-wide file slabs. Preserve the CDB
// order for a file compiled by several targets.
async function targetGraph(project,contexts,model,producers,signal) {
    const ids=new Map(),groups=[];
    function group(id) {
        if (!ids.has(id)) {
            ids.set(id,groups.length);
            groups.push({id,files:new Map(),dependencies:new Set()});
        }
        return ids.get(id);
    }
    const connect=(from,to)=>{
        if (from!==to) groups[from].dependencies.add(to);
    };
    const selected=new Map(contexts.map(ctx=>[ctx.command,ctx]));
    const owners=new Map(),bySDK=new Map(),byPackage=new Map();
    for (const dep of project.dependencies) {
        const id=group(model?.byName.get(dep.name)?.id || dep.name);
        byPackage.set(dep.name,id);
        for (const [sdk,local] of dep.pairs) {
            bySDK.set(key(sdk),id);
            groups[id].files.set(key(local),local);
        }
    }
    for (const c of project.commands) {
        const ctx=selected.get(c);
        const resolved=model?.byName.get(ctx?.target);
        const matches=model?.byFile.get(key(c.file));
        const node=matches?.find(t=>t.name===ctx?.target) || resolved ||
            (matches?.length===1 ? matches[0] : undefined);
        let id=ctx ? bySDK.get(key(c.file)) : byPackage.get(producers.get(c));
        if (id===undefined && (node || ctx?.target)) {
            id=group(node?.id || JSON.stringify([ctx.target,ctx.configuration]));
        }
        if (id===undefined) continue;
        if (node && bySDK.has(key(c.file))) connect(group(node.id),id);
        owners.set(c,id);
        groups[id].files.set(key(c.file),c.file);
    }
    if (!owners.size) return;
    if (model) {
        for (const [name,id] of ids) {
            const node=model.byID.get(name);
            if (!node) continue;
            for (const header of node.headers)
                if (within(project.root,header)) groups[id].files.set(key(header),header);
            for (const edge of node.edges) {
                const child=model.byID.get(edge);
                if (child && child.type!=='UTILITY' && child.type!=='EXECUTABLE') connect(id,group(edge));
            }
        }
    }

    // Resolve CMake's MSVC -reference values against the exact -ifcOutput
    // of the provider. The same module name can be valid in many targets.
    const imports=[];
    if (project.modules) {
        const outputs=new Map(),refs=[];
        for (const [c,id] of owners) {
            const output=name=>outputs.set(key(path.resolve(c.directory,name)),{id,file:c.file});
            if (c.output) output(c.output);
            for (const rsp of responses(c)) {
                if (!/\.modmap$/i.test(rsp)) continue;
                const text=await read(rsp,signal);
                for (const m of text.matchAll(/(?:^|\s)[-/](reference|ifcOutput)\s+(?:"([^"]+)"|(\S+))/gi)) {
                    const value=m[2]||m[3];
                    if (m[1].toLowerCase()==='ifcoutput') output(value);
                    else {
                        const at=value.indexOf('=');
                        if (at>0) refs.push([c,id,value.slice(0,at),key(path.resolve(c.directory,value.slice(at+1)))]);
                    }
                }
            }
        }
        for (const [c,id,name,pathKey] of refs) {
            const provider=outputs.get(pathKey);
            if (!provider) continue;
            connect(id,provider.id);
            imports.push([c.file,name,provider.file]);
        }
    }
    return {targets:groups.map(g=>({id:g.id,files:[...g.files.values()],dependencies:[...g.dependencies]})),imports};
}
module.exports={loadModel,linkedTargets,targetGraph};
