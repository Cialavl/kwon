'use strict';
// Read only the isolated inputs prepared by opencvFull.py. Each committed
// file is a complete list of the original UTF-16 query coordinates.
const {DatabaseSync}=require('node:sqlite');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const {adapter}=require('./dev');
const {key}=require(path.join(adapter,'clangd'));
const token={isCancellationRequested:false,onCancellationRequested:()=>({dispose(){}})};
const countSymbols=rows=>rows.reduce((n,s)=>n+1+countSymbols(s.children||[]),0);

async function run({client,root,build,dir,tag,focus=false}){
    const db=new DatabaseSync(path.join(dir,'results.sqlite3'),{enableDoubleQuotedStringLiterals:false});
    db.exec('PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=30000;');
    let measured;
    if (focus) {
        measured=JSON.parse(fs.readFileSync(path.join(dir,'focus-input.json'),'utf8'));
        assert.equal(measured.label,tag);
        assert.equal(measured.data.scope,'focus');
    } else {
        const stamp=db.prepare('SELECT version,state FROM kwon_versions WHERE label=?').get(tag);
        assert.ok(stamp && stamp.state!=='complete','prepare an isolated run first');
        measured=JSON.parse(stamp.version);
        assert.equal(measured.data.scope,'all');
    }
    const files=db.prepare('SELECT id,path,sha,n FROM files ORDER BY n DESC,id').all();
    const sites=db.prepare('SELECT id,line,col,word FROM sites WHERE file=? ORDER BY off');
    const recorded=db.prepare('SELECT file,n FROM runs WHERE label=?').all(tag);
    const done=new Map(recorded.map(r=>[r.file,r.n]));
    const result=db.prepare('INSERT INTO results(label,site,state,targets,meta) VALUES(?,?,?,?,?)');
    const save=db.prepare('INSERT INTO runs(label,file,n,seconds,meta) VALUES(?,?,?,?,?)');
    const mapped=new Map();
    function relative(file){
        if(!mapped.has(file)){
            const full=path.resolve(file);
            const inside=dir=>key(full).startsWith(key(dir)+path.sep);
            const relativeTo=dir=>path.relative(dir,full).split(path.sep).join('/');
            mapped.set(file,inside(root)?relativeTo(root):inside(build)?'@build/'+relativeTo(build):full);
        }
        return mapped.get(file);
    }
    const start=Date.now();
    let total=recorded.reduce((n,r)=>n+r.n,0), errors=0,outlineErrors=0;
    console.log('start',done.size,files.length,total,'sites');
    try {
        for (const row of files){
            if(done.has(row.id)){assert.equal(done.get(row.id),row.n);continue;}
            const file=path.resolve(root,row.path);
            assert.ok(key(file).startsWith(key(root)+path.sep));
            const raw=fs.readFileSync(file);
            assert.equal(crypto.createHash('sha256').update(raw).digest('hex'),row.sha,row.path);
            const text=raw.toString('utf8').replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
            const list=sites.all(row.id);
            assert.equal(list.length,row.n);
            const info={errors:0,outline:null};
            const began=Date.now();
            const rows=[];
            // A dead service must leave the file uncommitted, not turn every
            // remaining query into a miss. One document at a time, bounded LSP window.
            const watchdog=setTimeout(()=>client.dispose(new Error('File deadline: '+row.path)),600000);
            try{
                client.update(file,1,text,false);
                async function query({id,line,col}){
                    try{
                        const hits=await client.query('definition',file,1,{line:line-1,character:col-1},token);
                        const targets=[];
                        for(const h of hits){
                            const name=relative(h.path), l=h.range.start.line+1,c=h.range.start.character+1;
                            if(!targets.some(t=>t[0]===name && t[1]===l && t[2]===c))targets.push([name,l,c]);
                        }
                        let state=targets.length>1?'multi':targets.length?'single':'missing';
                        if(state==='single' && targets[0][0]===row.path && targets[0][1]===line && targets[0][2]===col)
                            state='self';
                        return [id,state,targets.length?JSON.stringify(targets):null,null];
                    }catch(e){
                        if(client.stopped) throw e;
                        ++info.errors;
                        return [id,'error',null,JSON.stringify({error:String(e).slice(0,500)})];
                    }
                }
                for(let n=0;n<list.length;n+=64)
                    rows.push(...await Promise.all(list.slice(n,n+64).map(query)));
                try{
                    if (!focus) {
                        const outline=await client.query('outline',file,1,null,token);
                        info.outline=countSymbols(outline||[]);
                    }
                }catch(e){
                    if(client.stopped) throw e;
                    info.outlineError=String(e).slice(0,500);
                    ++outlineErrors;
                }
            }finally{
                clearTimeout(watchdog);
                if(!client.stopped) client.close(file);
            }
            assert.equal(rows.length,row.n);
            db.exec('BEGIN IMMEDIATE');
            try{
                for(const r of rows)result.run(tag,...r);
                save.run(tag,row.id,row.n,(Date.now()-began)/1000,JSON.stringify(info));
                db.exec('COMMIT');
            }catch(e){db.exec('ROLLBACK');throw e;}
            done.set(row.id,row.n);
            total+=row.n;errors+=info.errors;
            if(done.size<=5 || done.size%10===0 || done.size===files.length){
                console.log('files',done.size,'/',files.length,'sites',total,'errors',errors,'outlineErrors',outlineErrors,
                    'elapsed',Math.round((Date.now()-start)/1000),row.path);
            }
        }
        assert.equal(total,measured.data.sites);
        assert.equal(done.size,measured.data.files);
    }finally{db.close();}
}
module.exports={run};
