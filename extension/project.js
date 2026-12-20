'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {key,drive} = require('./clangd');
const unit = /\.(c|cc|cpp|cxx|cppm|ixx|ccm|cxxm|mpp)$/i;
const {buildDirectories,cache,context,entries,includeImports,mergeDependencies,moduleFile,read,responses,within}=require('./cmake');
const {loadModel,linkedTargets,targetGraph}=require('./targets');
const exclude = new Set(['build','out','.cache','.kwon','.git','.vs','.vscode','node_modules','.pixi','cmakefiles']);
async function discover(root,settings,signal) {
    if (settings.buildDirectory)
        return {dir:path.resolve(root,settings.buildDirectory.replaceAll('$'+'{workspaceFolder}',root))};
    const candidates=await buildDirectories(root);
    const found = [];
    for (const dir of candidates) {
        try {await fs.access(path.join(dir,'compile_commands.json')); found.push(dir);}
        catch (e) {if (e.code!=='ENOENT') throw e;}
    }
    const config=settings.configuration?.toLowerCase();
    const first=(config && found.find(dir=>path.basename(dir).toLowerCase()===config)) || found[0] || root;
    // Prefer a matching File API reply when parallel build trees have the
    // same configuration. Keep the existing order across configurations.
    const label=path.basename(first).toLowerCase();
    const peers=found.filter(dir=>path.basename(dir).toLowerCase()===label);
    if (peers.length>1 && first!==root) {
        for (const dir of peers) {
            try {
                const model=await loadModel(dir,settings.configuration,signal);
                if (model && key(model.root)===key(root) &&
                    (!model.configuration || model.configuration.toLowerCase()===(config||label)))
                    return {dir,model};
            } catch {signal?.throwIfAborted();}
        }
    }
    return {dir:first};
}

async function scan(dir,children,commands,headers,signal) {
    for (const entry of await entries(dir)) {
        signal?.throwIfAborted();
        const file = path.join(dir,entry.name);
        if (entry.isDirectory()) {
            if (!exclude.has(entry.name.toLowerCase()) && !entry.name.startsWith('cmake-build-') &&
                !children.has(key(file))) await scan(file,children,commands,headers,signal);
        } else if (entry.isFile() && unit.test(file)) {
            const flags = /\.c$/i.test(file) ? ['clang','-xc','-std=c17'] : ['clang++','-xc++','-std=c++23'];
            commands.push({file,directory:dir,arguments:[...flags,file]});
        } else if (entry.isFile() && /\.(h|hpp|hh|hxx)$/i.test(file)) headers.push(file);
    }
}

// Preserve each actual command once. clangd owns the per-file command list,
// the foreground selection and the background queue for the entire folder.
async function select(contexts,settings,model,signal) {
    const unique = new Map();
    const allowed=settings.target && linkedTargets(model,settings.target);
    for (const ctx of contexts) {
        if (allowed && ctx.target && !allowed.has(ctx.target)) continue;
        unique.set(JSON.stringify(ctx.command),ctx.command);
    }
    const selected=[...unique.values()];
    if (settings.target) await includeImports(selected,contexts,signal);
    // Keep the actual std and std.compat interfaces. clangd builds its own
    // modules from these commands, independently of MSVC's IFC outputs.
    return selected;
}

function sourceModules(commands) {
    return commands.some(c=>moduleFile.test(c.file)) &&
        !commands.some(c=>/-fmodule-file=/.test(c.command || c.arguments.join(' ')));
}

// A regenerated CDB may be byte-for-byte unchanged. Conversely, MSVC response
// files can change flags without any changes in the main JSON.
async function fingerprint(project,signal) {
    const hash = createHash('sha256');
    hash.update(JSON.stringify([project.directory,project.variant,project.commands,project.dependencies,project.targets]));
    const inputs = new Set();
    for (const command of project.commands)
        for (const file of responses(command)) inputs.add(file);
    for (const file of inputs) {
        signal?.throwIfAborted();
        try { hash.update(await fs.readFile(file,{signal})); }
        catch (e) {if (e.code!=='ENOENT') throw e; hash.update('<missing>');}
        hash.update('\0');
    }
    return hash.digest('hex');
}

// A second CMake configuration can enable optional targets. Keep the active
// database authoritative, including all its variants for a shared source.
async function supplement(project,contexts,model,settings,excluded,signal) {
    const {directory,root}=project;
    const primary=await cache(directory,signal);
    const files=new Set(contexts.map(c=>key(c.command.file)));
    const fields=['CMAKE_GENERATOR','CMAKE_GENERATOR_PLATFORM','CMAKE_GENERATOR_TOOLSET',
        'CMAKE_BUILD_TYPE','CMAKE_CXX_COMPILER','CMAKE_C_COMPILER','CMAKE_CXX_COMPILER_TARGET',
        'CMAKE_TOOLCHAIN_FILE','CMAKE_SYSTEM_PROCESSOR','CMAKE_MSVC_RUNTIME_LIBRARY'];
    for (const entry of settings.additionalBuildDirectories) {
        const dir=drive(path.resolve(root,entry.replaceAll('$'+'{workspaceFolder}',root)));
        if (key(dir)===key(directory)) continue;
        const extra=await cache(dir,signal);
        if (!primary.CMAKE_HOME_DIRECTORY || !extra.CMAKE_HOME_DIRECTORY ||
            key(primary.CMAKE_HOME_DIRECTORY)!==key(extra.CMAKE_HOME_DIRECTORY) ||
            fields.some(field=>primary[field]!==extra[field])) {
            project.warnings.push('跳过不兼容的补充构建目录 '+dir);
            continue;
        }
        project.watchBuilds.add(dir);
        const text=await read(path.join(dir,'compile_commands.json'),signal);
        if (!text) {
            project.warnings.push('补充构建目录没有编译命令 '+dir);
            continue;
        }
        const added=[];
        for (const row of JSON.parse(text)) {
            const ctx=context(row,dir);
            const {file}=ctx.command;
            if (!unit.test(file) || files.has(key(file)) || !within(root,file) ||
                within(dir,file) || within(directory,file) || excluded.some(d=>within(d,file)) ||
                (ctx.configuration && ctx.configuration.toLowerCase()!==
                    (settings.configuration || model?.configuration || primary.CMAKE_BUILD_TYPE || '').toLowerCase()))
                continue;
            added.push(ctx);
        }
        if (!added.length) continue;
        const more=await loadModel(dir,settings.configuration,signal);
        if (more && key(more.root)===key(primary.CMAKE_HOME_DIRECTORY)) {
            if (!model) model=more;
            else {
                // CMake target IDs include the source directory, not the build
                // directory. Existing dependency nodes keep their active edges.
                for (const [id,node] of more.byID)
                    if (!model.byID.has(id)) model.byID.set(id,node);
                for (const [name,node] of more.byName)
                    if (!model.byName.has(name)) model.byName.set(name,node);
            }
        }
        for (const ctx of added) {
            files.add(key(ctx.command.file));
            contexts.push(ctx);
        }
    }
    return model;
}

async function loadProject(root,settings={},children=[],signal) {
    root = drive(root);
    const selected=await discover(root,settings,signal);
    const directory=drive(selected.dir);
    const excluded = children.filter(dir=>key(dir)!==key(root) && within(root,dir));
    let rows;
    try {
        rows = JSON.parse((await fs.readFile(path.join(directory,'compile_commands.json'),
            {encoding:'utf8',signal})).replace(/^\uFEFF/,''));
    } catch (e) {if (e.code!=='ENOENT') throw e;}
    const headers = [];
    const warnings=[];
    let model=selected.model;
    if (rows && !model) {
        try {model=await loadModel(directory,settings.configuration,signal);}
        catch (e) {
            signal?.throwIfAborted();
            warnings.push('CMake File API 暂不可读，使用编译清单和模块映射 '+String(e));
        }
    }
    const contexts=(rows||[]).map(row=>context(row,directory))
        .filter(ctx=>!excluded.some(dir=>within(dir,ctx.command.file)) &&
            (!settings.configuration || !ctx.configuration ||
             settings.configuration.toLowerCase()===ctx.configuration.toLowerCase()));
    const watchBuilds=new Set();
    if (rows && settings.additionalBuildDirectories?.length)
        model=await supplement({root,directory,warnings,watchBuilds},contexts,model,settings,excluded,signal);
    const commands=await select(contexts,settings,model,signal);
    if (!commands.length && rows?.length) throw new Error('所选目标或配置没有匹配的编译单元');
    if (!rows) await scan(root,new Set(excluded.map(key)),commands,headers,signal);
    const modules=sourceModules(commands);
    const partition = [settings.configuration,settings.target].filter(Boolean);
    if (!within(root,directory)) partition.unshift(key(root));
    const project = {root,directory:rows ? directory : root,commands,modules,
        variant:partition.length ? JSON.stringify(partition) : '',
        fallback:!rows,headers,watchDirectory:directory,
        configuration:settings.configuration,dependencies:[],warnings,
        interfaces:new Set(),watchSources:new Set(),watchBuilds,watchExports:new Set()};
    if (rows) {
        const producers=modules ? await mergeDependencies(project,settings.sourceRoots || [],excluded,signal) : new Map();
        project.targets=await targetGraph(project,contexts,model,producers,signal);
    }
    project.fingerprint = await fingerprint(project,signal);
    return project;
}
module.exports = {loadProject,unit,within};
