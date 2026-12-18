'use strict';
const vscode = require('vscode');
const path = require('node:path');
const fs = require('node:fs');
const {Clangd,key,locations} = require('./clangd');
const {loadProject,unit,within} = require('./project');
const {workspace} = vscode;
const owner = uri=>workspace.getWorkspaceFolder(uri)?.uri.toString();
const watcherGlob = '**/*.{cpp,c,cc,cxx,cppm,ccm,cxxm,mpp,ixx,h,hxx,hpp,hh,inc,ipp,inl,tpp,modmap,rsp}';
const configGlob = '**/{compile_commands.json,compile_flags.txt,CMakeCache.txt,CMakeLists.txt,CMake*Presets.json}';
const preferences = uri=>workspace.getConfiguration('kwon.cpp',uri);

const normal=text=>text.replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
const escapeRegExp=text=>text.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
const sourceFile=/\.(?:c|cc|cpp|cxx|cppm|ixx|ccm|cxxm)$/i;
const implementationFile=/\.(?:c|cc|cpp|cxx)$/i;
function symbolAt(doc,pos) {
    if (!pos) return;
    let line;
    try { line=doc.lineAt(pos.line); } catch { return; }
    const text=line.text;
    const words=/[A-Za-z_]\w*/g;
    for (let m; (m=words.exec(text));) {
        if (pos.character>=m.index && pos.character<=m.index+m[0].length) return m[0];
    }
    return undefined;
}
// Text fallback for a module interface declaration whose implementation is
// compiled in another TU (clangd cannot see the .cpp definition from a
// module consumer and returns an empty implementation result). Only
// definitions in source files of targets that own the interface are used.
function definitionsIn(text,name,file) {
    const results=[];
    const pattern=new RegExp('\\b'+escapeRegExp(name)+'\\s*\\(','g');
    for (let m; (m=pattern.exec(text));) {
        const start=m.index, lineStart=text.lastIndexOf('\n',start-1)+1;
        const prefix=text.slice(lineStart,start);
        if (/~\s*$/.test(prefix)) continue; // destructor is not the class/value definition
        if (prefix.includes('//')||prefix.includes('/*')||prefix.includes('*')||prefix.includes('"')) continue;
        if (/\b(?:return|if|else|while|for|switch|case|throw|new|delete|co_await|co_return|sizeof|decltype|alignof|noexcept)\b/.test(prefix)) continue;
        if (/[.>]$/.test(prefix.trimEnd()) || prefix.includes('=')) continue;
        let i=m.index+m[0].length-1, depth=0;
        for (;i<text.length;++i) {
            if (text[i]==='(') ++depth;
            else if (text[i]===')' && --depth===0) break;
        }
        if (depth!==0) continue;
        let paren=0, ok=false, bad=false;
        for (let j=i+1;j<text.length;++j) {
            const c=text[j];
            if (c==='(') ++paren;
            else if (c===')') {if (paren===0) {bad=true;break;} --paren;}
            else if (paren===0 && c===';') {bad=true;break;}
            else if (paren===0 && c==='{') {ok=true;break;}
            else if (paren===0 && c==='}') {bad=true;break;}
        }
        if (!ok||bad) continue;
        let line=0; for (let k=0;k<start;++k) if (text.charCodeAt(k)===10) ++line;
        const character=start-lineStart;
        results.push({path:file,range:{start:{line,character},end:{line,character:character+name.length}}});
    }
    return results;
}

// Resolve an actual source definition for a module interface symbol. clangd
// cannot see the .cpp implementation from a module consumer and returns an
// empty implementation result; search implementation files in the CMake
// targets that own the interface as a bounded fallback.
// A class/struct/enum/concept/using declaration in an interface is already the
// definition of the named entity; never replace it with a textual function-body
// match (e.g. a constructor or `~Workbench()` destructor with the same name).
function typeInterfaceHit(hits) {
    for (const hit of hits||[]) {
        if (!hit?.path || !hit.range?.start) continue;
        let text;
        try { text=normal(fs.readFileSync(hit.path,'utf8')); } catch { continue; }
        const line=(text.split('\n')[hit.range.start.line]||'');
        if (/^\s*(?:(?:export|extern(?:\s+"C\+\+")?|template\s*<[^>]*>)\s*)*(?:class|struct|union|enum|concept|using|typedef|namespace)\b/.test(line))
            return true;
    }
    return false;
}
// A function defined inline in the interface (`auto layout() { ... }`) has no
// separate .cpp implementation to search for; a textual name match in another
// class (AnnotationWindow::layout) must not replace clangd's real hit.
function interfaceHitHasBody(hits) {
    for (const hit of hits||[]) {
        if (!hit?.path || !hit.range?.start) continue;
        let text;
        try { text=normal(fs.readFileSync(hit.path,'utf8')); } catch { continue; }
        const lines=text.split('\n'); const offset=(lines.slice(0,hit.range.start.line).reduce((n,l)=>n+l.length+1,0))+(hit.range.start.character||0);
        const tail=text.slice(offset,offset+800); const brace=tail.indexOf('{'), semi=tail.indexOf(';');
        if (brace>=0 && (semi<0 || brace<semi)) return true;
    }
    return false;
}
function findModuleDefinitions(project,doc,pos,interfaces,cache,log=()=>{},hits=[]) {
    if (typeInterfaceHit(hits) || interfaceHitHasBody(hits)) return [];
    const name=symbolAt(doc,pos);
    if (!name || !project?.targets?.targets) return [];
    const interfaceFiles=new Map();
    for (const hit of interfaces||[])
        if (hit?.path && sourceFile.test(hit.path)) interfaceFiles.set(key(hit.path),hit.path);
    if (!interfaceFiles.size && /\.(?:ixx|cppm|ccm|cxxm)$/i.test(doc.fileName))
        interfaceFiles.set(key(doc.fileName),doc.fileName);
    if (!interfaceFiles.size) return [];
    const definitions=[], seen=new Set();
    for (const target of project.targets.targets) {
        const files=target.files || [];
        if (!files.some(file=>interfaceFiles.has(key(file)))) continue;
        for (const file of files) {
            if (!implementationFile.test(file) || seen.has(key(file))) continue;
            seen.add(key(file));
            let text;
            try {
                const mtime=fs.statSync(file).mtimeMs;
                const cached=cache.get(key(file));
                if (cached?.mtime===mtime) text=cached.text;
                else {
                    text=normal(fs.readFileSync(file,'utf8'));
                    cache.set(key(file),{mtime,text});
                }
            } catch {continue;}
            definitions.push(...definitionsIn(text,name,file));
        }
    }
    if (definitions.length)
        log('模块实现 '+name+' → '+definitions.map(h=>path.basename(h.path)+':'+(h.range.start.line+1)).join(', ')+'\n');
    return definitions;
}

// clangd returns bogus non-empty definitions for identifiers inside an
// import/module directive (e.g. `wav` -> a local variable / another module's
// namespace). Resolve the full module name from the project import graph first.
function moduleDefinition(project,doc,pos) {
    if (!pos || !project) return;
    let line;
    try { line=doc.lineAt(pos.line).text; } catch { return; }
    if (!/^\s*(?:export\s+)?(?:import|module)\b/.test(line)) return;
    const names=/([A-Za-z_]\w*(?:(?:\.|:)[A-Za-z_]\w*)*)/g;
    let token;
    for (let m; (m=names.exec(line));) {
        if (pos.character>=m.index && pos.character<=m.index+m[0].length) {
            token=m[0];
            break;
        }
    }
    if (!token || token==='import' || token==='export' || token==='module') return;
    const file=key(doc.fileName);
    const matches=new Map();
    for (const [from,name,to] of project.targets?.imports || []) {
        if (name===token && key(from)===file && to) matches.set(key(to),to);
    }
    if (matches.size!==1) return;
    const target=[...matches.values()][0];
    let range={start:{line:0,character:0},end:{line:0,character:0}};
    try {
        const lines=fs.readFileSync(target,'utf8').replace(/^\uFEFF/,'').split(/\r?\n/);
        for (let i=0;i<lines.length;i++) {
            const m=new RegExp('\\bmodule\\s+'+token.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'(?![\\w.:])').exec(lines[i]);
            if (m) {
                const start=m.index+m[0].length-token.length;
                range={start:{line:i,character:start},end:{line:i,character:start+token.length}};
                break;
            }
        }
    } catch {}
    return {path:target,range};
}

function register(context,output,rootsFile) {
    const executable = context.asAbsolutePath('native/bin/clangd.exe');
    const folders = new Map();
    let roots=[];
    try {
        roots=Object.entries(JSON.parse(fs.readFileSync(rootsFile,'utf8').replace(/^\uFEFF/,''))).map(([k,v])=>[k.replace(/%USERPROFILE%/g,process.env.USERPROFILE||require('node:os').homedir()),v.replace(/%USERPROFILE%/g,process.env.USERPROFILE||require('node:os').homedir())]);
    } catch (e) {
        if (e.code!=='ENOENT') output.appendLine('读取本机源码映射失败 '+String(e));
    }

    // Only a unique consumer can claim a document outside all workspace
    // roots. A workspace folder that owns the path always has precedence.
    function folderFor(doc) {
        const id=owner(doc.uri);
        if (id) return folders.get(id);
        const file=key(doc.fileName);
        const matches=[...folders.values()].filter(f=>f.inputs?.has(file) || f.aliases?.has(file));
        return matches.length===1 ? matches[0] : undefined;
    }

    async function sameSource(file,other) {
        try {
            const [a,b]=await Promise.all([file,other].map(f=>fs.promises.readFile(f,'utf8')));
            return normal(a)===normal(b);
        } catch {return false;}
    }

    class Folder {
        constructor(folder) {
            this.folder=folder;
            this.root=folder.uri.fsPath;
            this.id=folder.uri.toString();
            this.tag='[clangd '+folder.name+'] ';
            this.log=text=>output.append(this.tag+text);
            this.watchers=[];
            this.events=new Map();
            this.revision=0;
            this.controller=new AbortController();
            this.watch(this.root,configGlob,true);
            this.watch(this.root,'**/.cmake/api/v1/reply/index-*.json',true);
            this.watch(this.root,watcherGlob);
            this.ready=Promise.resolve();
            this.refresh();
        }

        watch(dir,glob,config=false,subscriptions=this.watchers) {
            const watcher=workspace.createFileSystemWatcher(new vscode.RelativePattern(dir,glob));
            const change=(uri,type)=>{
                if (this.closed || /[\\/](?:\.kwon|\.cache[\\/]clangd)[\\/]/i.test(uri.fsPath)) return;
                if (within(this.root,uri.fsPath) && owner(uri)!==this.id) return;
                const file=uri.fsPath;
                const metadata=config || /\.(modmap|rsp)$/i.test(file);
                if (metadata || (type!==2 && unit.test(file)) || this.interfaces?.has(key(file))) {
                    clearTimeout(this.refreshTimer);
                    this.refreshTimer=setTimeout(()=>this.refresh(),1250);
                }
                if (metadata) return;
                ++this.revision;
                this.events.set(key(file),{file,type});
                clearTimeout(this.timer);
                this.timer=setTimeout(()=>this.flush(),240);
            };
            subscriptions.push(watcher,watcher.onDidChange(u=>change(u,2)),
                watcher.onDidCreate(u=>change(u,1)),watcher.onDidDelete(u=>change(u,3)));
        }

        // Serialize reconfiguration. A burst of build-system writes can request
        // one more check while discovery is running, never a second live client.
        refresh() {
            if (this.closed) return;
            if (this.refreshing) {this.again=true;return;}
            this.refreshing=true;
            this.ready=this.start().catch(e=>{
                if (!this.closed) this.log(String(e)+'\n');
            }).finally(()=>{
                this.refreshing=false;
                if (this.again) {this.again=false;this.refresh();}
            });
        }

        watchDependencies(project) {
            for (const w of this.external || []) w.dispose();
            this.external=[];
            const dir=project.watchDirectory;
            if (!within(this.root,dir)) {
                this.watch(dir,configGlob,true,this.external);
                this.watch(dir,'.cmake/api/v1/reply/index-*.json',true,this.external);
                this.watch(dir,watcherGlob,false,this.external);
            }
            this.interfaces=project.interfaces;
            for (const folder of project.watchSources) {
                if (!within(this.root,folder) && !within(dir,folder) &&
                    ![...project.watchSources].some(parent=>key(parent)!==key(folder) && within(parent,folder)))
                    this.watch(folder,watcherGlob,false,this.external);
            }
            for (const folder of project.watchBuilds) {
                this.watch(folder,'{compile_commands.json,CMakeCache.txt,install_manifest.txt}',true,this.external);
                this.watch(folder,'**/*.{modmap,rsp}',true,this.external);
            }
            for (const folder of project.watchExports)
                this.watch(folder,'{target-*.cmake,*.ifc}',true,this.external);
            for (const message of project.warnings) this.log(message+'\n');
        }

        async start() {
            const cfg=preferences(this.folder.uri);
            const settings=Object.fromEntries(['target','configuration','buildDirectory'].map(k=>[k,cfg.get(k,'')]));
            settings.sourceRoots=roots;
            const project=await loadProject(this.root,settings,
                (workspace.workspaceFolders || []).map(f=>f.uri.fsPath),this.controller.signal);
            if (this.closed) return;
            this.project=project;
            this.watchDependencies(project);
            if (this.client && !this.client.stopped && this.fingerprint===project.fingerprint) {
                this.log('编译清单和响应文件未变，继续当前索引任务\n');
                return;
            }
            if (this.client) {
                ++this.revision;
                this.client.dispose();
                await this.client.exited;
                if (this.closed) return;
                this.client=undefined;
            }
            const source=project.fallback ? '源码候选' : 'compile_commands.json';
            this.inputs=new Set(project.commands.map(c=>key(c.file)));
            this.aliases=new Map();
            this.sources=new Map();
            for (const dep of project.dependencies) {
                this.log('CMake '+dep.name+' → '+dep.target+' ('+dep.directory+')，合并 '+dep.added+' 条编译命令\n');
                for (const [sdk,local] of dep.pairs) {
                    this.aliases.set(key(local),sdk);
                    this.sources.set(key(sdk),local);
                }
            }
            for (const {file} of project.commands) {
                if (this.sources.has(key(file))) continue;
                for (const [sdk,src] of roots) {
                    if (!within(sdk,file)) continue;
                    const other=path.resolve(src,path.relative(sdk,file));
                    if (this.inputs.has(key(other))) continue;
                    this.aliases.set(key(other),file);
                    this.sources.set(key(file),other);
                }
            }
            const count=this.inputs.size;
            this.log(source+' '+project.directory+' '+project.variant+'，'+count+
                ' 个源文件，'+project.commands.length+' 条编译命令\n');
            if (!count && !workspace.textDocuments.some(d=>this.owns(d))) return;
            this.fingerprint=project.fingerprint;
            const client=this.client=new Clangd(executable,project,this.log);
            this.log('启动 clangd PID '+client.process.pid+'\n');
            await client.ready;
            if (this.closed) return;
            client.initialized=true;
            const active=vscode.window.activeTextEditor?.document;
            if (active && this.owns(active)) client.active(active.fileName);
            for (const doc of workspace.textDocuments.filter(doc=>this.owns(doc))
                .sort((a,b)=>Number(unit.test(a.fileName))-Number(unit.test(b.fileName)))) this.update(doc);
            this.flush();
        }

        owns(doc) {
            return doc.uri.scheme==='file' && doc.languageId==='cpp' && folderFor(doc)===this;
        }

        // clangd resolves module-name identifiers to unrelated AST symbols;
        // always resolve import/module directives from the project module graph.
        moduleDefinition(doc,pos) { return moduleDefinition(this.project,doc,pos); }

        findImplementation(doc,pos,interfaces=[],hits=[]) {
            if (!this._sourceCache) this._sourceCache=new Map();
            return findModuleDefinitions(this.project,doc,pos,interfaces,this._sourceCache,text=>this.log(text),hits);
        }

        async sourceLocations(hits) {
            return Promise.all(hits.map(async hit=>{
                const source=this.sources.get(key(hit.path));
                if (!source || owner(vscode.Uri.file(source)) ||
                    workspace.textDocuments.some(doc=>doc.isDirty &&
                        (key(doc.fileName)===key(source) || key(doc.fileName)===key(hit.path))) ||
                    !await sameSource(hit.path,source)) return hit;
                return {...hit,path:source};
            }));
        }

        update(doc,closed=false) {
            if (!this.owns(doc)) return;
            const client=this.client;
            if (!client?.initialized || client.stopped) return;
            // A mapped checkout can differ from the installed version.
            // Let the first navigation verify it before opening its AST.
            if (!closed && this.aliases.has(key(doc.fileName)) &&
                !client.documents.has(key(doc.fileName))) return;
            const revision=client.revision;
            if (closed) client.release(doc.fileName,doc.isDirty);
            else client.update(doc.fileName,doc.version,doc.getText(),doc.isDirty);
            if (revision!==client.revision) ++this.revision;
        }

        flush() {
            clearTimeout(this.timer);
            if (this.closed || !this.events.size) return;
            if (!this.client?.initialized || this.client.stopped) return;
            this.client.changed([...this.events.values()]);
            this.events.clear();
        }

        dispose() {
            this.closed=true;
            this.controller.abort();
            clearTimeout(this.timer);
            clearTimeout(this.refreshTimer);
            for (const w of this.watchers) w.dispose();
            for (const w of this.external || []) w.dispose();
            this.client?.dispose();
        }
    }

    function dispose() {
        for (const f of folders.values()) f.dispose();
        folders.clear();
    }
    function configure() {
        const active=new Set();
        for (const folder of workspace.workspaceFolders || []) {
            if (!workspace.isTrusted || folder.uri.scheme!=='file') continue;
            const id=folder.uri.toString();
            active.add(id);
            if (folders.has(id)) folders.get(id).refresh();
            else folders.set(id,new Folder(folder));
        }
        for (const [id,f] of folders) {
            if (!active.has(id)) {f.dispose(); folders.delete(id);}
        }
    }
    const update=(doc,closed)=>folderFor(doc)?.update(doc,closed);
    context.subscriptions.push({dispose},workspace.onDidChangeWorkspaceFolders(configure),
        vscode.window.onDidChangeActiveTextEditor(editor=>{
            if (!editor) return;
            const client=folderFor(editor.document)?.client;
            if (client?.initialized) client.active(editor.document.fileName);
        }),
        workspace.onDidGrantWorkspaceTrust(configure),
        workspace.onDidChangeConfiguration(e=>{if (e.affectsConfiguration('kwon.cpp')) configure();}),
        workspace.onDidOpenTextDocument(doc=>update(doc)),
        workspace.onDidCloseTextDocument(doc=>update(doc,true)),
        workspace.onDidChangeTextDocument(e=>{if (e.contentChanges.length) update(e.document);}));
    configure();

    return async (op,doc,pos,token)=>{
        const version=doc.version;
        const external=!owner(doc.uri);
        if (external) await Promise.all([...folders.values()].map(f=>f.ready));
        const folder=folderFor(doc);
        if (!folder) return;
        const id=folder.id;
        folder.flush();
        if (!folder.refreshing && (!folder.client || folder.client.stopped)) folder.refresh();
        const stale=()=>token.isCancellationRequested || doc.isClosed || doc.version!==version ||
            folder.closed || folder!==folders.get(id) || folderFor(doc)!==folder || !workspace.isTrusted;
        await folder.ready;
        if (stale()) return;
        const sdk=folder.aliases.get(key(doc.fileName));
        if (sdk && !await sameSource(doc.fileName,sdk)) {
            if (stale()) return;
            if (folder.client?.initialized && !folder.client.stopped) folder.client.close(doc.fileName);
            folder.log('外部源码与编译清单中的接口不同，保留原文件上下文\n');
            return;
        }
        if (stale()) return;
        const revision=folder.revision;
        const client=folder.client;
        const position=pos && {line:pos.line,character:pos.character};
        let result;
        try {
            if (!client?.initialized || client.stopped) throw new Error('clangd 未就绪');
            if (external && pos) folder.log('外部文件 '+doc.fileName+' → '+op+' '+(pos.line+1)+'\n');
            client.update(doc.fileName,version,doc.getText(),doc.isDirty);
            const module=(pos && (op==='definition' || op==='declaration' || op==='implementation')) ? folder.moduleDefinition(doc,pos) : undefined;
            if (module) {
                // clangd's heuristic definition for module-name segments is wrong/unrelated;
                // the module import graph is authoritative even when clangd returns non-empty.
                folder.log('模块 '+doc.lineAt(pos.line).text.trim()+' → '+module.path+'\n');
                result=[module];
            } else {
                const coldDelay=(op==='outline' || op==='tokens') ? 500 : 0;
                result=await client.query(op,doc.fileName,version,position,token,coldDelay);
            }
            if (op==='definition' || op==='implementation') {
                const hits=result||[];
                const interfaceExt=/\.(?:ixx|cppm|ccm|cxxm)$/i;
                const onlyInterfaces=hits.length>0 && hits.every(h=>interfaceExt.test(h.path));
                if ((op==='definition' && onlyInterfaces) ||
                    (op==='implementation' && (hits.length===0 || onlyInterfaces))) {
                    let base=hits;
                    if (!base.length) {
                        if (interfaceExt.test(doc.fileName)) base=[{path:doc.fileName}];
                        else if (client?.initialized && !client.stopped) {
                            try { base=await client.query('definition',doc.fileName,version,position,token)||[]; }
                            catch { base=[]; }
                        }
                        if (stale()) return;
                    }
                    const impl=folder.findImplementation(doc,pos,base,hits);
                    if (impl.length) result=impl;
                }
            }
            if ((op==='references' || op==='usages') && Array.isArray(result) && result.length<=1) {
                // clangd queried at a call/usage may return only that occurrence;
                // resolve the declaration and query references from there so
                // Shift+F12 on a call site still lists declaration and all callers.
                try {
                    const defs=await client.query('definition',doc.fileName,version,position,token)||[];
                    if (stale()) return;
                    const def=defs.find(h=>h?.path && sourceFile.test(h.path));
                    if (def) {
                        const k=key(def.path);
                        let defVersion=1, item=client.documents.get(k);
                        if (item) defVersion=item.version;
                        else client.update(def.path,defVersion,normal(fs.readFileSync(def.path,'utf8')),false);
                        const start=def.range?.start || {line:0,character:0};
                        const more=await client.query(op,def.path,defVersion,start,token)||[];
                        if (stale()) return;
                        const merged=new Map();
                        for (const hit of [...(result||[]),...more])
                            merged.set(key(hit.path)+':'+hit.range.start.line+':'+hit.range.start.character,hit);
                        result=[...merged.values()];
                        folder.log('调用处引用补全 '+symbolAt(doc,pos)+' → '+result.length+' 处\n');
                    }
                } catch {}
            }
            if (locations.has(op) && result?.length) result=await folder.sourceLocations(result);
        } catch (e) {
            if (!stale()) folder.log(String(e)+'\n');
            return;
        }
        if (stale() || revision!==folder.revision) return;
        return result;
    };
}
module.exports={register,definitionsIn,symbolAt,findModuleDefinitions,typeInterfaceHit,interfaceHitHasBody,moduleDefinition};