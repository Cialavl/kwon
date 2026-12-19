'use strict';
// The extension owns process lifetime and editor snapshots. All symbol lookup,
// dependency tracking, ASTs and disk shards live in this folder's clangd.
const {spawn} = require('node:child_process');
const {pathToFileURL, fileURLToPath} = require('node:url');
const path = require('node:path');
const fs = require('node:fs');
const crypto = require('node:crypto');
// VS Code lowercases drive letters. Use the same spelling for LSP and the CDB.
const drive = file => file.replace(/^[a-z]:/,letter=>letter.toUpperCase());
const uri = file => pathToFileURL(drive(file)).href;
const key = file => path.normalize(file).toLowerCase();
const locations = new Set(['definition','declaration','implementation','type','references','usages']);
const methods = {
    definition:'definition', declaration:'declaration', implementation:'functionBody', type:'typeDefinition',
    references:'references', usages:'references', outline:'documentSymbol',
    hover:'hover', complete:'completion', tokens:'semanticTokens/full'
};
const tokenTypes = 'variable parameter function method property class interface enum enumMember type unknown namespace typeParameter concept macro modifier operator bracket label comment'.split(' ');
const tokenModifiers = 'declaration definition deprecated readonly static deduced abstract virtual dependentName defaultLibrary usedAsMutableReference usedAsMutablePointer constructorOrDestructor userDefined functionScope classScope fileScope globalScope local inactive classConstructor'.split(' ');
const textDocument = {
    documentSymbol:{hierarchicalDocumentSymbolSupport:true,
        symbolKind:{valueSet:Array.from({length:26},(_,i)=>i+1)}},
    hover:{contentFormat:['markdown','plaintext']},
    completion:{completionItem:{snippetSupport:true,documentationFormat:['markdown','plaintext']},
        completionItemKind:{valueSet:Array.from({length:25},(_,i)=>i+1)}},
    semanticTokens:{requests:{full:true},tokenTypes,tokenModifiers,formats:['relative']}
};

function semanticData(data,legend) {
    // clangd can use multiple internal kinds for the same LSP token name.
    // Map the negotiated legend instead of assuming its numeric order.
    const kinds=legend.tokenTypes.map(name=>tokenTypes.indexOf(name));
    const flags=legend.tokenModifiers.map(name=>{
        const id=tokenModifiers.indexOf(name);
        let mask=id<0 ? 0 : 1<<id;
        if (name==='functionScope') mask|=1<<tokenModifiers.indexOf('local');
        if (name==='constructorOrDestructor') mask|=1<<tokenModifiers.indexOf('classConstructor');
        return mask;
    });
    const mapped=new Uint32Array(data);
    for (let i=0;i<mapped.length;i+=5) {
        const kind=kinds[data[i+3]];
        mapped[i+3]=kind>=0 ? kind : tokenTypes.indexOf('unknown');
        // clangd emits the comment token for preprocessor-inactive regions.
        let mask=tokenTypes[kind]==='comment' ? 1<<tokenModifiers.indexOf('inactive') : 0;
        for (let bits=data[i+4]>>>0;bits;bits=(bits & (bits-1))>>>0) {
            mask|=flags[31-Math.clz32(bits & -bits)] || 0;
        }
        mapped[i+4]=mask;
    }
    return mapped;
}

const CACHE_MAX_AGE_MS = 14 * 24 * 60 * 60 * 1000;
const CACHE_MAX_BYTES = 64 * 1024 * 1024;
const PCH_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;
const MODULE_ORPHAN_AGE_MS = 24 * 60 * 60 * 1000;

function pruneCacheFiles(dir, {maxAgeMs, maxBytes}) {
    let files;
    try { files = fs.readdirSync(dir, {withFileTypes:true}).filter(e=>e.isFile()).map(e=>{
        const file=path.join(dir,e.name);
        try { const s=fs.statSync(file); return {file,size:s.size,mtime:s.mtimeMs}; } catch { return null; }
    }).filter(Boolean); } catch { return {removed:0,bytes:0}; }
    const now=Date.now(); let removed=0, bytes=0;
    const keep=[];
    for (const item of files) {
        if (now-item.mtime>maxAgeMs) { try { fs.unlinkSync(item.file); removed++; bytes+=item.size; } catch {} }
        else keep.push(item);
    }
    keep.sort((a,b)=>b.mtime-a.mtime); let total=0, kept=0;
    for (const item of keep) {
        if (kept>0 && total+item.size>maxBytes) { try { fs.unlinkSync(item.file); removed++; bytes+=item.size; } catch {} continue; }
        total+=item.size; kept++;
    }
    return {removed,bytes};
}
function pruneOldPchDirs(dir) {
    let removed=0; const now=Date.now();
    try {
        for (const e of fs.readdirSync(dir,{withFileTypes:true})) {
            if (!e.isDirectory() || !e.name.startsWith('kwon-pch-')) continue;
            const p=path.join(dir,e.name);
            try { if (now-fs.statSync(p).mtimeMs>PCH_MAX_AGE_MS) { fs.rmSync(p,{recursive:true,force:true,maxRetries:1}); removed++; } } catch {}
        }
    } catch {}
    return removed;
}
// Remove only short-lived clangd artifacts (failed-build temporaries and
// copy-on-read BMI versions), never stable published M*.pcm cache entries.
function pruneOrphanModuleArtifacts(dir) {
    let removed=0, bytes=0; const now=Date.now(); const stack=[dir];
    while (stack.length) {
        const parent=stack.pop(); let entries;
        try { entries=fs.readdirSync(parent,{withFileTypes:true}); } catch { continue; }
        for (const e of entries) {
            const p=path.join(parent,e.name);
            if (e.isDirectory()) { stack.push(p); continue; }
            const temp=/\.tmp-/.test(e.name), versioned=/-\d{8}-\d{6}-\d{6}\.pcm$/.test(e.name);
            if (!temp && !versioned) continue;
            try {
                const s=fs.statSync(p);
                // On Windows an open/mapped BMI cannot be deleted, so a failed
                // unlink protects other live clangd sessions. Completed or killed
                // sessions leave copy-on-read versions behind; remove them now
                // instead of waiting for the 3-day compiler GC. On other platforms
                // keep an age guard because unlinking open files is allowed.
                if (!(process.platform==='win32' && versioned) && now-s.mtimeMs<=MODULE_ORPHAN_AGE_MS) continue;
                if (temp && now-s.mtimeMs<=5*60*1000) continue;
                fs.unlinkSync(p); removed++; bytes+=s.size;
            } catch {}
        }
    }
    return {removed,bytes};
}
function maintainForegroundCaches(root) {
    const base=path.join(root,'.kwon');
    const outline=pruneCacheFiles(path.join(base,'client-outline'),{maxAgeMs:CACHE_MAX_AGE_MS,maxBytes:CACHE_MAX_BYTES});
    const tokens=pruneCacheFiles(path.join(base,'client-tokens'),{maxAgeMs:CACHE_MAX_AGE_MS,maxBytes:CACHE_MAX_BYTES});
    const pch=pruneOldPchDirs(path.join(base,'pch'));
    return {removed:outline.removed+tokens.removed+pch, bytes:outline.bytes+tokens.bytes};
}
function maintainCaches(root) {
    const foreground=maintainForegroundCaches(root);
    const modules=pruneOrphanModuleArtifacts(path.join(root,'.kwon','modules'));
    return {removed:foreground.removed+modules.removed, bytes:foreground.bytes+modules.bytes};
}

// Compile-command hashes include the resource directory path. Keep that path
// stable inside the project's cache so extension upgrades can reuse module
// BMIs. New caches use a directory junction to the bundled resource headers:
// this avoids copying ~7.5 MB of headers per project and avoids hashing every
// header on each clangd start. Legacy copied directories keep the stamped
// copy path below.
function stableResourceDir(executable, root) {
    const source = path.resolve(path.dirname(executable), '..', 'lib', 'clang', '23');
    if (!fs.existsSync(path.join(source, 'include'))) return undefined;
    const target = path.join(root, '.kwon', 'toolchain', 'clang', '23-p1467');
    try {
        const existing=fs.lstatSync(target);
        if (existing.isSymbolicLink()) {
            let current; try { current=fs.readlinkSync(target); } catch {}
            if (current && path.resolve(current).toLowerCase()===source.toLowerCase()) return target;
            try { fs.unlinkSync(target); } catch { return target; }
        } else if (existing.isDirectory()) {
            // Legacy per-project copy: preserve it only when its stamp is valid.
            const stamp = path.join(target, '.kwon-resource-sha256');
            if (!fs.existsSync(stamp)) return target;
            return ensureCopiedResourceDir(source,target,stamp);
        }
    } catch (e) { if (e.code!=='ENOENT') { /* fall through to link/copy */ } }
    try {
        fs.mkdirSync(path.dirname(target), {recursive:true});
        fs.symlinkSync(source, target, 'junction');
        return target;
    } catch {}
    return ensureCopiedResourceDir(source,target,path.join(target,'.kwon-resource-sha256'));
}
function ensureCopiedResourceDir(source,target,stamp) {
    const hash = crypto.createHash('sha256');
    const visit = dir => {
        for (const entry of fs.readdirSync(dir, {withFileTypes:true}).sort((a,b)=>a.name<b.name?-1:a.name>b.name?1:0)) {
            const file = path.join(dir, entry.name);
            if (entry.isDirectory()) visit(file);
            else if (entry.isFile()) {
                hash.update(path.relative(source, file).replace(/\\/g, '/'));
                hash.update('\0');
                hash.update(fs.readFileSync(file));
            }
        }
    };
    visit(source);
    const signature = hash.digest('hex');
    if (fs.existsSync(path.join(target, 'include')) && fs.existsSync(stamp) &&
        fs.readFileSync(stamp, 'utf8').trim() === signature)
        return target;
    fs.mkdirSync(path.dirname(target), {recursive:true});
    fs.cpSync(source, target, {recursive:true, force:true});
    fs.writeFileSync(stamp, signature + '\n');
    return target;
}

// Dev uses the real workspace, paths and compilation database. Only storage
// moves. A directory chosen by a cold/warm test also scopes its cache.
const isDev=exe=>/^clangd-dev(?:\.exe)?$/i.test(path.basename(exe));
function projectCacheRoot(executable,project) {
    if (!isDev(executable)) return project.root;
    const dev=process.env.KWON_DEV_ROOT;
    if (!dev || !path.isAbsolute(dev)) throw new Error('clangd-dev requires KWON_DEV_ROOT');
    const prefix=key(fs.realpathSync(dev))+path.sep;
    const inside=dir=>fs.existsSync(dir) && key(fs.realpathSync(dir)).startsWith(prefix);
    if (inside(project.root)) return project.root; // Self-contained fixture.
    const scope=inside(project.directory) ? project.directory : dev;
    const id=crypto.createHash('sha256').update(key(path.resolve(project.root))).digest('hex').slice(0,24);
    return path.join(scope,'projects',id);
}

class Clangd {
    constructor(executable, project, log = ()=>{}) {
        this.log = log;
        this.pending = new Map();
        this.documents = new Map();
        this.retained = new Map();
        this.cache = new Map();
        this.lookupCache = new Map();
        this.diagnostics = new Map();
        const cacheRoot=projectCacheRoot(executable,project);
        this.cacheRoot=cacheRoot;
        this.diskCache = path.join(cacheRoot,'.kwon','client-outline');
        this.projectFingerprint = project && project.fingerprint || '';
        this.sequence = this.revision = 0;
        this.buffer = Buffer.alloc(0);
        // PCHs are private to this child, kept under the owning project's
        // .kwon directory and removed when the child exits.
        const parent=path.join(cacheRoot,'.kwon','pch');
        fs.mkdirSync(parent,{recursive:true});
        // Cache housekeeping is off the clangd startup/foreground path. It only
        // removes expired client results and orphan temporary artifacts; it never
        // deletes stable published BMIs or live result files.
        setImmediate(()=>{
            try {
                const pruned=maintainCaches(cacheRoot);
                if (pruned.removed) log(`缓存清理: ${pruned.removed} 个过期/孤立文件, ${(pruned.bytes/1048576).toFixed(1)} MiB\n`);
            } catch {}
        });
        const temp=this.temp=fs.mkdtempSync(path.join(parent,'kwon-pch-'));
        const env={...process.env,TEMP:temp,TMP:temp,TMPDIR:temp};
        const resourceDir=stableResourceDir(executable, cacheRoot);
        const isolated=isDev(executable);
        if (isolated) {
            env.CLANG_MODULE_CACHE_PATH=path.join(cacheRoot,'.kwon','implicit-modules');
            delete env.CINDEXTEST_PREAMBLE_FILE;
            log('dev cache '+cacheRoot+'\n');
        }
        this.process = spawn(executable, ['--background-index','--background-index-priority=background',
            ...(isolated ? ['--project-cache-root='+cacheRoot] : []),
            '--clang-tidy=false',
            ...(project.modules ? ['--experimental-modules-support'] : []),
            '--enable-config=false','--use-dirty-headers','--pch-storage=disk',
            ...(resourceDir ? ['--resource-dir='+resourceDir] : []),
            '--log=info','-j=6'], {cwd:project.root, env, windowsHide:true, stdio:'pipe'});
        const child = this.process;
        this.exited = new Promise(resolve=>child.once('close',code=>{
            // A forced shutdown may leave temporary PCH files behind.
            if (path.dirname(temp)!==parent || !path.basename(temp).startsWith('kwon-pch-'))
                return resolve(code);
            fs.rm(temp,{recursive:true,force:true,maxRetries:3},err=>{
                if (err) log('PCH cleanup failed '+err.message+'\n');
                resolve(code);
            });
        }));
        child.stdout.on('data', chunk => {
            try { this.receive(chunk); }
            catch (err) { this.dispose(err); }
        });
        child.stderr.setEncoding('utf8').on('data', log);
        child.stdin.on('error', err=>this.dispose(err));
        child.on('error', err=>this.dispose(err));
        child.on('exit', code=>this.dispose(new Error('clangd exited ' + code)));
        this.ready = this.request('initialize', {
            processId:process.pid, rootUri:uri(project.root), clientInfo:{name:'Kwon'},
            capabilities:{general:{positionEncodings:['utf-16']},textDocument},
            initializationOptions:{
                compilationDatabasePath:drive(project.directory), projectVariant:project.variant,
                projectCommands:JSON.stringify(project.commands),
                projectTargets:project.targets && JSON.stringify({...project.targets,navigationOnly:true}),
                fallbackFlags:['-xc++','-std=c++23']
            }
        }).then(({capabilities})=>{
            this.legend=capabilities.semanticTokensProvider?.legend;
            this.notify('initialized',{});
        });
        this.ready.catch(err=>this.dispose(err));
    }

    send(data) {
        if (this.stopped) throw new Error('clangd stopped');
        const json = JSON.stringify({jsonrpc:'2.0',...data});
        this.process.stdin.write('Content-Length: '+Buffer.byteLength(json)+'\r\n\r\n'+json);
    }

    notify(method,params) { this.send({method,params}); }

    active(file) {
        if (!this.stopped) this.notify('textDocument/active',{uri:uri(file)});
    }

    request(method,params,token) {
        if (this.stopped || token?.isCancellationRequested)
            return Promise.reject(new Error('cancelled'));
        const id = ++this.sequence;
        const start=Date.now();
        return new Promise((resolve,reject)=>{
            let cancel,timer;
            const finish = (error,value)=>{
                clearTimeout(timer);
                cancel?.dispose();
                this.pending.delete(id);
                if (error || Date.now()-start>=500)
                    this.log?.('LSP #'+id+' '+method+' '+(error?.message || 'done')+
                        ' '+(Date.now()-start)+'ms '+(params?.textDocument?.uri || '')+'\n');
                if (error) reject(error);
                else resolve(value);
            };
            this.pending.set(id,finish);
            cancel = token?.onCancellationRequested(()=>{
                finish(new Error('cancelled'));
                this.notify('$/cancelRequest',{id});
            });
            // The editor owns cancellation. A cold module preamble can take
            // longer than the deadline for an unattended script request.
            if (!token && method!=='sync') timer=setTimeout(()=>{
                finish(new Error(method+' timed out'));
                if (method==='initialize') this.dispose();
                else this.notify('$/cancelRequest',{id});
            },method==='initialize'?30000:15000);
            try { this.send({id,method,params}); }
            catch (err) { finish(err); }
        });
    }

    // Only editor requests with the same snapshot and parameters share an
    // LSP id. Each caller owns its cancellation and scripts keep their timeout.
    shared(item,op,method,params,token) {
        if (token.isCancellationRequested) return Promise.reject(new Error('cancelled'));
        const flights=item.flights ??= new Map();
        let flight=flights.get(op);
        const pos=params.position;
        if (flight && (flight.revision!==this.revision ||
            flight.pos?.line!==pos?.line || flight.pos?.character!==pos?.character)) {
            flight.abort(new Error('cancelled'));
            flight=null;
        }
        if (!flight) {
            const listeners=new Set();
            let cancel;
            const finish=(err,value)=>{
                if (flights.get(op)===flight) flights.delete(op);
                for (const listener of listeners) listener(err,value);
                listeners.clear();
            };
            flight={pos,revision:this.revision,listeners,abort(err){finish(err);cancel?.();}};
            flights.set(op,flight);
            this.request(method,params,{
                onCancellationRequested(fn){cancel=fn;return {dispose(){cancel=null;}};}
            }).then(value=>finish(null,value),err=>finish(err));
        }
        return new Promise((resolve,reject)=>{
            let subscription;
            const done=(err,value)=>{
                subscription?.dispose();
                flight.listeners.delete(done);
                if (err) reject(err);
                else resolve(value);
            };
            flight.listeners.add(done);
            subscription=token.onCancellationRequested(()=>{
                const error=new Error('cancelled');
                done(error);
                if (!flight.listeners.size) flight.abort(error);
            });
        });
    }

    invalidate(item) {
        if (item?.flights)
            for (const flight of item.flights.values()) flight.abort(new Error('stale document'));
    }

    receive(chunk) {
        this.buffer = Buffer.concat([this.buffer,chunk]);
        for (;;) {
            const end = this.buffer.indexOf('\r\n\r\n');
            if (end < 0) return;
            const length = Number(/Content-Length:\s*(\d+)/i.exec(
                this.buffer.toString('ascii',0,end))?.[1]);
            if (!Number.isSafeInteger(length)) throw new Error('Invalid LSP header');
            if (this.buffer.length < end+4+length) return;
            const message = JSON.parse(this.buffer.toString('utf8',end+4,end+4+length));
            this.buffer = this.buffer.subarray(end+4+length);
            if (message.method) {
                if (message.method === 'textDocument/publishDiagnostics')
                    this.diagnostics?.set(message.params.uri, message.params);
                if (message.id !== undefined)
                    this.send({id:message.id,error:{code:-32601,message:'Unsupported client method'}});
                continue;
            }
            this.pending.get(message.id)?.(message.error && new Error(message.error.message),message.result);
        }
    }

    // Full replacements keep the document snapshot aligned after
    // undo. Rebuild a consumer's preamble lazily when a different draft changed.
    update(file,version,text,dirty=true) {
        const k = key(file), norm = text.replace(/^\uFEFF/,'');
        let old = this.documents.get(k);
        // An editor taking over a temporary draft owns its lifetime, even
        // if its initial version and contents happen to be identical.
        if (old?.temporaryUsers) {
            delete old.temporaryUsers;
            if (old.version===version && old.text!==norm) {
                this.closeKey(k);
                ++this.revision;
            }
            old=this.documents.get(k);
        }
        // Keep the revision that clangd actually parsed. Reopening identical
        // text says nothing about changes to headers while the tab was closed.
        if (old && old.retained) {
            if (old.version === version && old.text === norm) {
                old.retained = false;
                old.dirty = dirty;
                old.reopened = true;
                this.retained.delete(k);
                return;
            }
            this.closeKey(k);
            old = undefined;
            ++this.revision;
            const item = {uri:uri(file),version,text:norm,dirty,revision:this.revision};
            this.documents.set(k,item);
            this.notify('textDocument/didOpen',{textDocument:{
                uri:item.uri,languageId:'cpp',text:item.text,version}});
            return;
        }
        if (old && old.version === version) {
            old.dirty = dirty;
            return;
        }
        if (old && old.version > version) throw new Error('stale document');
        this.invalidate(old);
        // Merely viewing an unedited file doesn't change the project's inputs.
        // Keep didOpen/didClose, but don't invalidate other files' preambles.
        if (old || dirty) ++this.revision;
        const item = {uri:uri(file),version,text:norm,dirty,revision:this.revision};
        this.documents.set(k,item);
        if (!old) this.notify('textDocument/didOpen',{textDocument:{
            uri:item.uri,languageId:'cpp',text:item.text,version}});
        else this.change(item,old.revision!==item.revision-1);
    }

    change(item,forceRebuild) {
        this.notify('textDocument/didChange',{textDocument:{uri:item.uri,version:item.version},
            contentChanges:[{text:item.text}],forceRebuild,wantDiagnostics:true});
        item.revision = this.revision;
    }

    closeKey(k) {
        const item = this.documents.get(k);
        this.retained?.delete(k);
        if (item) {
            this.invalidate(item);
            this.documents.delete(k);
            if (item.dirty) ++this.revision;
            this.notify('textDocument/didClose',{textDocument:{uri:item.uri}});
        }
    }

    close(file) { this.closeKey(key(file)); }

    async queryAtDefinition(op,file,position,token) {
        const k=key(file);
        let item=this.documents.get(k);
        if (!item) {
            this.update(file,1,fs.readFileSync(file,'utf8'),false);
            item=this.documents.get(k);
            item.temporaryUsers=0;
        }
        if (item.temporaryUsers===undefined)
            return this.query(op,file,item.version,position,token);
        ++item.temporaryUsers;
        try { return await this.query(op,file,item.version,position,token); }
        finally {
            if (this.documents.get(k)===item && item.temporaryUsers && --item.temporaryUsers===0)
                this.closeKey(k);
        }
    }

    // Called when the editor closes a document. Clean snapshots remain open in
    // clangd (bounded LRU) so reopening the same tab hits the retained AST.
    release(file,dirty=false) {
        this.retained ??= new Map();
        const k = key(file), item = this.documents.get(k);
        if (!item) return;
        if (dirty || item.dirty) { this.closeKey(k); return; }
        item.retained = true;
        this.retained.delete(k);
        this.retained.set(k,true);
        while (this.retained.size > 6) {
            const oldest = this.retained.keys().next().value;
            this.closeKey(oldest);
        }
    }

    changed(events) {
        ++this.revision;
        // With --use-dirty-headers every open draft overlays the filesystem.
        // Drop only snapshots that have no editor, before notifying the index.
        for (const {file} of events) {
            const k=key(file), item=this.documents.get(k);
            if (item?.retained || item?.temporaryUsers) this.closeKey(k);
        }
        this.notify('workspace/didChangeWatchedFiles',{
            changes:events.map(({file,type})=>({uri:uri(file),type}))});
    }

    resultDiskPath(op,file,version,text) {
        if (!this.diskCache) return null;
        const h=crypto.createHash('sha256');
        h.update(op); h.update('\0'); h.update(key(file)); h.update('\0'); h.update(String(version));
        h.update('\0'); h.update(this.projectFingerprint); h.update('\0'); h.update(text);
        const dir=op==='tokens' ? path.join(path.dirname(this.diskCache),'client-tokens') : this.diskCache;
        return path.join(dir,h.digest('hex')+'.json');
    }

    coldWait(ms,token) {
        if (!(ms>0) || !token) return Promise.resolve();
        if (token.isCancellationRequested) return Promise.reject(new Error('cancelled'));
        return new Promise((resolve,reject)=>{
            let done=false,timer;
            const finish=err=>{
                if(done) return;
                done=true; clearTimeout(timer);
                try { subscription?.dispose(); } catch {}
                if(err) reject(err); else resolve();
            };
            timer=setTimeout(()=>finish(),ms);
            const subscription=token.onCancellationRequested?.(()=>finish(new Error('cancelled')));
        });
    }

    async query(op,file,version,position,token,coldDelay=0) {
        if (!Object.hasOwn(methods,op)) throw new Error('unknown clangd operation '+op);
        const item = this.documents.get(key(file));
        if (!item || item.version !== version) throw new Error('stale document');
        if (item.revision !== this.revision) {
            this.change(item,true);
            item.skipDisk=true;
        }
        const revision = this.revision;
        // Outline and semantic tokens are pure functions of a clean snapshot.
        // Keep the last successful results so closing/reopening a clean tab can
        // be answered immediately even if its AST was evicted from clangd.
        this.cache ??= new Map();
        const cacheKey = op+'\0'+key(file)+'\0'+item.version;
        this.lookupCache ??= new Map();
        // Navigation depends on the asynchronously changing project index.
        // Even a non-empty definition may just be a declaration fallback.
        const lookupCacheable=op==='hover';
        const lookupKey=op+'\0'+key(file)+'\0'+item.version+'\0'+(position?String(position.line)+':'+String(position.character):'');
        if (lookupCacheable && item.reopened && !item.dirty && !token?.isCancellationRequested) {
            const hit=this.lookupCache.get(lookupKey);
            if (hit && hit.revision===revision) return hit.value;
        }
        if ((op==='outline' || op==='tokens') && !item.dirty) {
            const hit = this.cache.get(cacheKey);
            if (hit && hit.revision === revision) {
                if (token?.isCancellationRequested) throw new Error('cancelled');
                return hit.value;
            }
            // Outline/token results of an unchanged file survive extension
            // or VS Code restarts; the first request renders before clangd parses.
            if (!item.skipDisk && !token?.isCancellationRequested) {
                const disk=this.resultDiskPath(op,file,version,item.text);
                if (disk) {
                    try {
                        const raw=JSON.parse(await fs.promises.readFile(disk,'utf8'));
                        if (Array.isArray(raw)) {
                            const value=op==='tokens' ? Uint32Array.from(raw) : raw;
                            this.cache.set(cacheKey,{revision,value});
                            return value;
                        }
                    } catch {}
                }
            }
        }
        // Cache misses may start a multi-second cold AST build. Let transient
        // tab switches cancel before sending the request to clangd.
        if (coldDelay>0) await this.coldWait(coldDelay,token);
        const params = {textDocument:{uri:item.uri}};
        if (op!=='outline' && op!=='tokens') params.position=position;
        if (op==='references' || op==='usages') params.context={includeDeclaration:op==='references'};
        const method='textDocument/'+methods[op];
        const result = token && (op==='outline' || op==='tokens' || op==='hover')
            ? await this.shared(item,op,method,params,token)
            : await this.request(method,params,token);
        if (revision !== this.revision || this.documents.get(key(file)) !== item ||
            token?.isCancellationRequested) throw new Error('stale document');
        let value = result;
        if (locations.has(op))
            value = (result || []).map(hit=>({path:fileURLToPath(hit.uri),range:hit.range}));
        else if (op==='tokens' && result && this.legend)
            value = semanticData(result.data,this.legend);
        if (lookupCacheable && !item.dirty && revision===this.revision && !token?.isCancellationRequested) {
            const nonEmpty=Array.isArray(value) ? value.length>0 : value!==undefined && value!==null;
            if (nonEmpty) {
                this.lookupCache.delete(lookupKey);
                this.lookupCache.set(lookupKey,{revision,value});
                while(this.lookupCache.size>128) this.lookupCache.delete(this.lookupCache.keys().next().value);
            }
        }
        if ((op==='outline' || op==='tokens') && !item.dirty && revision===this.revision) {
            this.cache.delete(cacheKey);
            this.cache.set(cacheKey,{revision,value});
            while (this.cache.size > 64) this.cache.delete(this.cache.keys().next().value);
            try {
                if (op==='outline' || op==='tokens') {
                    const disk=this.resultDiskPath(op,file,version,item.text);
                    if (disk) {
                        fs.mkdirSync(path.dirname(disk),{recursive:true});
                        const tmp=disk+'.tmp-'+process.pid+'-'+crypto.randomBytes(4).toString('hex');
                        const serialized=op==='tokens' ? Array.from(value) : value;
                        const data=JSON.stringify(serialized);
                        // Do not block foreground navigation on serializing/writing
                        // large Outline/token results; atomic rename still applies.
                        fs.promises.writeFile(tmp,data).then(()=>fs.promises.rename(tmp,disk)).catch(()=>{
                            try { fs.unlinkSync(tmp); } catch {}
                        });
                    }
                }
            } catch {}
        }
        return value;
    }

    navigate(op,file,version,position,token) {
        return this.query(op,file,version,position,token);
    }

    dispose(error = new Error('project closed')) {
        if (this.stopped) return;
        this.stopped = true;
        for (const finish of this.pending.values()) finish(error);
        this.process.kill();
    }
}
module.exports = {Clangd,key,drive,locations,tokenTypes,tokenModifiers,stableResourceDir,maintainCaches,pruneCacheFiles,projectCacheRoot};
