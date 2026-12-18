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

// Compile-command hashes include the resource directory path. Keep that path
// stable inside the project's cache so extension upgrades can reuse module
// BMIs built by an earlier installed version. Copy the bundled headers only
// when their content changes.
function stableResourceDir(executable, root) {
    const source = path.resolve(path.dirname(executable), '..', 'lib', 'clang', '23');
    if (!fs.existsSync(path.join(source, 'include'))) return undefined;
    // Bump this tag whenever the bundled compiler's module/PCH ABI changes
    // (0.10.79+ P1467 builtin types changed BuiltinType/PREDEF IDs). Different
    // path => different compile-command hash => old incompatible PCMs ignored.
    const target = path.join(root, '.kwon', 'toolchain', 'clang', '23-p1467');
    const stamp = path.join(target, '.kwon-resource-sha256');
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

class Clangd {
    constructor(executable, project, log = ()=>{}) {
        this.log = log;
        this.pending = new Map();
        this.documents = new Map();
        this.retained = new Map();
        this.cache = new Map();
        this.lookupCache = new Map();
        this.diagnostics = new Map();
        this.diskCache = project && project.root ? path.join(project.root,'.kwon','client-outline') : null;
        this.projectFingerprint = project && project.fingerprint || '';
        this.sequence = this.revision = 0;
        this.buffer = Buffer.alloc(0);
        // PCHs are private to this child, kept under the owning project's
        // .kwon directory and removed when the child exits.
        const parent=path.join(project.root,'.kwon','pch');
        fs.mkdirSync(parent,{recursive:true});
        const temp=this.temp=fs.mkdtempSync(path.join(parent,'kwon-pch-'));
        const env={...process.env,TEMP:temp,TMP:temp,TMPDIR:temp};
        const resourceDir=stableResourceDir(executable, project.root);
        this.process = spawn(executable, ['--background-index','--background-index-priority=background',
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
        const old = this.documents.get(k);
        // A clean closed editor stays open in clangd so its parsed AST can be
        // reused when the same snapshot is opened again. Any content/version
        // change falls back to a real close + didOpen.
        if (old && old.retained) {
            if (old.version === version && old.text === norm) {
                old.retained = false;
                old.dirty = dirty;
                old.revision = this.revision;
                old.reopened = true;
                this.retained.delete(k);
                return;
            }
            this.closeKey(k);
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

    // Called when the editor closes a document. Clean snapshots remain open in
    // clangd (bounded LRU) so reopening the same tab hits the retained AST.
    release(file,dirty=false) {
        this.retained ??= new Map();
        const k = key(file), item = this.documents.get(k);
        if (!item) return;
        if (dirty || item.dirty) { this.closeKey(k); return; }
        item.retained = true;
        item.revision = this.revision;
        this.retained.delete(k);
        this.retained.set(k,true);
        while (this.retained.size > 6) {
            const oldest = this.retained.keys().next().value;
            this.closeKey(oldest);
        }
    }

    changed(events) {
        ++this.revision;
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
        if (item.revision !== this.revision) this.change(item,true);
        const revision = this.revision;
        // Outline and semantic tokens are pure functions of a clean snapshot.
        // Keep the last successful results so closing/reopening a clean tab can
        // be answered immediately even if its AST was evicted from clangd.
        this.cache ??= new Map();
        const cacheKey = op+'\0'+key(file)+'\0'+item.version;
        this.lookupCache ??= new Map();
        const lookupCacheable=op==='hover'||op==='definition'||op==='declaration'||op==='implementation'||op==='type'||op==='references'||op==='usages';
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
            if (!token?.isCancellationRequested) {
                const disk=this.resultDiskPath(op,file,version,item.text);
                if (disk) {
                    try {
                        const raw=JSON.parse(fs.readFileSync(disk,'utf8'));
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
            this.lookupCache.delete(lookupKey);
            this.lookupCache.set(lookupKey,{revision,value});
            while(this.lookupCache.size>128) this.lookupCache.delete(this.lookupCache.keys().next().value);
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
                        const tmp=disk+'.tmp-'+process.pid;
                        const serialized=op==='tokens' ? Array.from(value) : value;
                        fs.writeFileSync(tmp,JSON.stringify(serialized));
                        fs.renameSync(tmp,disk);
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
module.exports = {Clangd,key,drive,locations,tokenTypes,tokenModifiers};