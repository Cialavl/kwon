'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {key,drive} = require('./clangd');
const moduleFile = /\.(cppm|ixx|ccm|cxxm|mpp)$/i;
const within = (dir,file)=>{
    const rel = path.relative(dir,file);
    return rel!=='..' && !rel.startsWith('..'+path.sep) && !path.isAbsolute(rel);
};

async function entries(dir) {
    try {return await fs.readdir(dir,{withFileTypes:true});}
    catch (e) {if (['ENOENT','ENOTDIR','EACCES'].includes(e.code)) return []; throw e;}
}

async function buildDirectories(root) {
    const candidates = [root];
    for (const name of ['build','out/build']) {
        const dir = path.join(root,name);
        candidates.push(dir);
        const children = (await entries(dir)).filter(x=>x.isDirectory());
        children.sort((a,b)=>a.name.localeCompare(b.name));
        for (const child of children) candidates.push(path.join(dir,child.name));
    }
    return candidates;
}

function context(row,directory) {
    const dir = drive(path.resolve(directory,row.directory || '.'));
    const file = drive(path.resolve(dir,row.file));
    const output = (row.output || row.command || row.arguments.join(' ')).replaceAll('\\','/');
    const target = row.target || /CMakeFiles\/([^/]+)\.dir\//i.exec(output)?.[1] || '';
    const configuration = row.configuration ||
        /CMakeFiles\/[^/]+\.dir\/(Debug|Release|RelWithDebInfo|MinSizeRel)\//i.exec(output)?.[1] || '';
    const command = {directory:dir,file};
    if (row.arguments) command.arguments = row.arguments;
    else command.command = row.command;
    if (row.output) command.output = row.output;
    return {target,configuration,command};
}

// Read generated metadata only. In particular, never run find_package,
// an install script, or a compiler from a dependency's command line.
const local=file=>path.isAbsolute(file) && !/^[\\/]{2}/.test(file) && !file.includes('$');
async function read(file,signal) {
    try {return (await fs.readFile(file,{encoding:'utf8',signal})).replace(/^\uFEFF/,'');}
    catch (e) {if (['ENOENT','ENOTDIR','EACCES'].includes(e.code)) return ''; throw e;}
}
async function cache(dir,signal) {
    const text=await read(path.join(dir,'CMakeCache.txt'),signal);
    return Object.fromEntries(Array.from(text.matchAll(/^([^/#\s:]+):\w+=(.*)$/gm),m=>[m[1],m[2].trim()]));
}

function responses(command) {
    const args=command.arguments || Array.from(command.command.matchAll(
        /(?:^|\s)(?:"@([^"]+)"|@"([^"]+)"|@([^\s"]+))/g),m=>'@'+(m[1]||m[2]||m[3]));
    return args.filter(arg=>arg.startsWith('@')).map(arg=>path.resolve(command.directory,arg.slice(1)));
}

// An explicit application target leaves out CMake's synthesized module
// targets. Follow the actual BMI references, not every package in the cache.
async function includeImports(selected,contexts,signal) {
    const outputs=new Map(),groups=new Map();
    for (const {target,command:c} of contexts) {
        if (!target || !moduleFile.test(c.file) || !c.output) continue;
        const output=key(path.resolve(c.directory,c.output));
        const id=/@synth_\d+$/.test(target) ? path.dirname(output)+'\0'+target : output;
        outputs.set(output,id);
        if (!groups.has(id)) groups.set(id,[]);
        groups.get(id).push(c);
    }
    const seen=new Set(selected);
    const visited=new Set();
    for (const command of selected) {
        for (const rsp of responses(command)) {
            if (!/\.modmap$/i.test(rsp)) continue;
            const text=await read(rsp,signal);
            for (const match of text.matchAll(/[-/]reference\s+"?[^=\r\n]+=([^"\r\n]+)/gi)) {
                const id=outputs.get(key(path.resolve(command.directory,match[1].trim())));
                if (!id || visited.has(id)) continue;
                visited.add(id);
                for (const dep of groups.get(id)) {
                    if (!seen.has(dep)) {seen.add(dep); selected.push(dep);}
                }
            }
        }
    }
}

// The CMake export pairs each installed module interface with its BMI.
// For MSVC IFC 0.44 the primary source name is in the header's string
// table (same layout as tools/ifc_probe/ifc_reader.py). It is only a hint:
// require a matching CMake target and compare all the public interfaces.
async function originalInterface(ifc,signal) {
    let data;
    try {data=await fs.readFile(ifc,{signal});}
    catch (e) {signal?.throwIfAborted();return;}
    if (data.length<72 || data.toString('latin1',0,4)!=='TQE\x1a' || data.readUInt16LE(36)!==0x2c00 ||
        !createHash('sha256').update(data.subarray(36)).digest().equals(data.subarray(4,36))) return;
    const table=data.readUInt32LE(44), limit=table+data.readUInt32LE(48);
    const start=table+data.readUInt32LE(56);
    if (start>=limit || limit>data.length) return;
    const end=data.indexOf(0,start);
    if (end<0 || end>=limit) return;
    const file=data.toString('utf8',start,end);
    if (local(file)) return drive(path.normalize(file));
}

async function packageDirs(values,files) {
    const dirs=new Map();
    for (const [name,dir] of Object.entries(values)) {
        if (!local(dir)) continue;
        if (/_DIR$/i.test(name) && !/^CMAKE_|_(SOURCE|BINARY)_DIR$/i.test(name) &&
            files.some(file=>within(path.resolve(dir,'../../..'),file))) dirs.set(key(dir),path.normalize(dir));
        if (/_ROOT$/i.test(name) && files.some(file=>within(dir,file))) {
            const cmake=path.join(dir,'lib','cmake');
            for (const item of await entries(cmake))
                if (item.isDirectory()) {
                    const folder=path.join(cmake,item.name);
                    dirs.set(key(folder),folder);
                }
        }
    }
    return dirs.values();
}

// CXX_MODULES_DIRECTORY belongs to the exporting project and can be renamed.
async function moduleDirectories(dir,signal) {
    const folders=new Set();
    for (const file of await entries(dir)) {
        if (!file.isFile() || !/\.cmake$/i.test(file.name)) continue;
        const text=await read(path.join(dir,file.name),signal);
        for (const m of text.matchAll(/include\(\s*"\$\{CMAKE_CURRENT_LIST_DIR\}\/([^"]*cxx-modules-[^"/]+\.cmake)"/gi)) {
            const folder=path.dirname(path.resolve(dir,m[1]));
            if (within(dir,folder)) folders.add(folder);
        }
    }
    if (!folders.size) folders.add(path.join(dir,'modules'));
    return folders;
}

async function exportedModules(folder,files,signal) {
    const exports=[];
    for (const item of await entries(folder)) {
        if (!/^target-.*\.cmake$/i.test(item.name)) continue;
        const metadata=path.join(folder,item.name);
        const text=await read(metadata,signal);
        const target=/set_property\(\s*TARGET\s+"([^"]+)"\s+PROPERTY\s+IMPORTED_CXX_MODULES_(\w+)/i.exec(text);
        if (!target) continue;
        const interfaces=[];
        for (const [,rel,bmi] of text.matchAll(/"[^"\r\n=]+=\$\{_IMPORT_PREFIX\}\/([^",]+),\$\{_IMPORT_PREFIX\}\/([^"]+\.ifc)"/gi)) {
            const suffix=path.sep+key(rel);
            const sdk=files.find(f=>key(f).endsWith(suffix) && within(f.slice(0,-suffix.length),metadata));
            if (!sdk) continue;
            const prefix=sdk.slice(0,-suffix.length);
            const ifc=path.resolve(prefix,bmi);
            if (within(prefix,ifc)) interfaces.push({sdk,ifc});
        }
        if (interfaces.length) exports.push({name:target[1],config:target[2],metadata,interfaces});
    }
    return exports;
}

async function producerBuilds(source,config,signal) {
    const dirs=new Map();
    for (let parent=path.dirname(source);parent!==path.dirname(parent);parent=path.dirname(parent)) {
        if (!await read(path.join(parent,'CMakeLists.txt'),signal)) continue;
        const builds=await buildDirectories(parent);
        for (const name of ['CMakePresets.json','CMakeUserPresets.json']) {
            const text=await read(path.join(parent,name),signal);
            if (!text) continue;
            let presets;
            try {presets=JSON.parse(text).configurePresets;}
            catch {continue;}
            if (!Array.isArray(presets)) continue;
            for (const preset of presets) {
                if (typeof preset?.binaryDir!=='string') continue;
                const dir=path.resolve(parent,preset.binaryDir.replaceAll('$'+'{sourceDir}',parent)
                    .replaceAll('$'+'{presetName}',preset.name));
                if (local(dir)) builds.push(dir);
            }
        }
        for (const dir of new Set(builds)) {
            const values=await cache(dir,signal);
            if (!values.CMAKE_HOME_DIRECTORY || key(values.CMAKE_HOME_DIRECTORY)!==key(parent)) continue;
            if (config && values.CMAKE_BUILD_TYPE && values.CMAKE_BUILD_TYPE.toUpperCase()!==config.toUpperCase()) continue;
            dirs.set(key(dir),dir);
        }
    }
    return dirs.values();
}

async function matchProducer(dep,roots,project,signal) {
    const pairs=[];
    for (const {sdk,ifc} of dep.interfaces) {
        project.watchSources.add(path.dirname(sdk));
        project.interfaces.add(key(sdk));
        project.watchExports.add(path.dirname(ifc));
        const known=roots.find(([dir])=>within(dir,sdk));
        const source=await originalInterface(ifc,signal);
        const candidates=new Set([source,known && path.resolve(known[1],path.relative(known[0],sdk))]);
        const installed=(await read(sdk,signal)).replace(/\r\n/g,'\n');
        let match;
        for (const file of candidates) {
            if (file) {
                project.watchSources.add(path.dirname(file));
                project.interfaces.add(key(file));
            }
            if (file && installed && key(file)!==key(sdk) &&
                (await read(file,signal)).replace(/\r\n/g,'\n')===installed) {
                match=file;break;
            }
        }
        if (!match) return;
        pairs.push([sdk,match]);
    }
    const builds=[];
    for (const dir of await producerBuilds(pairs[0][1],dep.config,signal)) {
        project.watchBuilds.add(dir);
        const manifest=await read(path.join(dir,'install_manifest.txt'),signal);
        const installed=new Set(manifest.split(/\r?\n/).map(key));
        builds.push({dir,verified:pairs.every(([sdk])=>installed.has(key(sdk)))});
    }
    // If the known installer is still regenerating its database, don't
    // silently switch to some other configuration of the same checkout.
    const matches=[];
    const verified=builds.filter(b=>b.verified);
    for (const {dir} of verified.length ? verified : builds) {
        const db=path.join(dir,'compile_commands.json');
        const text=await read(db,signal);
        if (!text) continue;
        let rows;
        try {rows=JSON.parse(text).map(row=>context(row,dir));}
        catch {continue;}
        const targets=new Map();
        for (const {target,configuration,command} of rows) {
            if (!target || (configuration && configuration.toUpperCase()!==dep.config.toUpperCase())) continue;
            if (!targets.has(target)) targets.set(target,[]);
            targets.get(target).push(command);
        }
        for (const [target,commands] of targets) {
            // CMake may repeat all public interfaces in one BMI-only target
            // per consumer. These do not own the library's implementation.
            if (/@synth_\d+$/.test(target) && commands.every(c=>/\.bmi$/i.test(c.output))) continue;
            const files=new Set(commands.map(c=>key(c.file)));
            if (!pairs.every(([,source])=>files.has(key(source)))) continue;
            matches.push({dir,target,commands,pairs});
        }
    }
    if (matches.length===1) return matches[0];
}

async function mergeDependencies(project,roots,children,signal) {
    const {commands,directory,root}=project;
    const producers=new Map();
    const external=commands.filter(c=>moduleFile.test(c.file) && !within(root,c.file)).map(c=>c.file);
    if (!external.length) return producers;
    const values=await cache(directory,signal);
    const seen=new Set(commands.map(c=>JSON.stringify(c)));
    const used=new Set();
    const packages=[];
    for (const dir of await packageDirs(values,external)) {
        for (const folder of await moduleDirectories(dir,signal))
            packages.push(...await exportedModules(folder,external,signal));
    }
    // A package can expose several configurations. Prefer the selected
    // configuration; single-config imported SDKs may be Release-only.
    for (const dep of packages) {
        signal?.throwIfAborted();
        const config=project.configuration || values.CMAKE_BUILD_TYPE;
        const variants=packages.filter(item=>item.name===dep.name);
        if (variants.length>1 && dep.config.toUpperCase()!==config?.toUpperCase()) continue;
        if (used.has(dep.name)) continue;
        project.watchExports.add(path.dirname(dep.metadata));
        const match=await matchProducer(dep,roots,project,signal);
        if (!match) {
            project.warnings.push(dep.name+' 未匹配到唯一且接口一致的原工程目标，保留消费工程命令');
            continue;
        }
        used.add(dep.name);
        const {target,dir,commands:producer,pairs}=match;
        const aliases=new Set(pairs.map(([,file])=>key(file)));
        let added=0;
        for (const c of producer) {
            // Keep the consumer's installed module providers. Indexing both
            // versions of a public partition makes the module name ambiguous.
            if (aliases.has(key(c.file)) || children.some(child=>within(child,c.file))) continue;
            const id=JSON.stringify(c);
            if (seen.has(id)) continue;
            seen.add(id);
            commands.push(c);
            producers.set(c,dep.name);
            project.watchSources.add(path.dirname(c.file));
            ++added;
        }
        project.dependencies.push({name:dep.name,target,directory:dir,configuration:dep.config,
            metadata:dep.metadata,added,pairs});
    }
    return producers;
}

module.exports={buildDirectories,cache,context,entries,includeImports,mergeDependencies,moduleFile,read,responses,within};
