'use strict';
// Run only with the original VS Code executable and the private test profile.
const vscode=require('vscode');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const base=path.resolve(__dirname,'../../build/dev/tools/ifc_probe/navigation-host');
const root=path.join(base,'workspace');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const command=(...args)=>vscode.commands.executeCommand(...args);
let socket,id=0;
const report={version:vscode.version,checks:[]};
async function connect(){
    const log=fs.readFileSync(path.join(base,'background.err'),'utf8');
    const [port,session]=fs.readFileSync(path.join(base,'extension-profile-dev/DevToolsActivePort'),'utf8').trim().split(/\r?\n/);
    assert.match(port,/^\d+$/);
    assert.ok(session && log.includes('127.0.0.1:'+port+session),'Expected private test profile');
    assert.ok(vscode.env.appRoot.toLowerCase().startsWith('c:\\program files\\microsoft vs code\\'));
    const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
    const ui=tabs.find(t=>t.type==='page' && t.url.includes('/workbench/workbench.html'));
    assert.ok(ui);
    socket=new WebSocket(ui.webSocketDebuggerUrl);
    await new Promise((ok,fail)=>{socket.onopen=ok;socket.onerror=fail;});
}
function call(method,params={}){
    const seq=++id;
    return new Promise((ok,fail)=>{
        const timeout=setTimeout(()=>fail(Error('Timeout for '+method)),6000);
        socket.onmessage=e=>{
            const resp=JSON.parse(e.data);
            if(resp.id!==seq)return;
            clearTimeout(timeout);
            if(resp.error)fail(Error(resp.error.message));
            else ok(resp.result);
        };
        socket.send(JSON.stringify({id:seq,method,params}));
    });
}
async function inspect(read){
    const result=await call('Runtime.evaluate',{expression:'('+read.toString()+')()',returnByValue:true});
    if(result.exceptionDetails)throw Error(result.exceptionDetails.exception?.description);
    return result.result.value;
}
async function shot(name){
    const info=await call('Page.captureScreenshot',{format:'png'});
    fs.writeFileSync(path.join(base,name+'.png'),Buffer.from(info.data,'base64'));
}
async function waitFor(get,valid,n=40){
    let value;
    for(let k=0;k<n;k++){
        value=await get();
        if(valid(value))return value;
        await sleep(200);
    }
    throw Error('Not observed: '+String(JSON.stringify(value)).slice(0,550));
}
// The fixtures live only in the private test directory, outside the VSIX.
function pictures(){
    const zlib=require('node:zlib');
    function chunk(type,bytes) {
        const parts=Buffer.concat([Buffer.from(type),bytes]);
        const length=Buffer.alloc(4),crc=Buffer.alloc(4);
        length.writeUInt32BE(bytes.length);
        crc.writeUInt32BE(zlib.crc32(parts));
        return Buffer.concat([length,parts,crc]);
    }
    function png(w,h,rgb) {
        const head=Buffer.alloc(13),rows=Buffer.alloc(h*(w*3+1));
        head.writeUInt32BE(w);head.writeUInt32BE(h,4);head[8]=8;head[9]=2;
        // Uncompressed solid fixtures cross the renderer size limit without
        // relying on a particular compressor, photo or random noise.
        const solid=Array.isArray(rgb);
        if(solid){
            const color=Buffer.from(rgb);
            for(let y=0;y<h;y++) rows.fill(color,y*(3*w+1)+1,(y+1)*(3*w+1));
        }else for (let y=0;y<h;y++) for (let x=0;x<w;x++) {
            const offset=(3*w+1)*y+3*x+1;
            const color=rgb(x/w,y/h);
            for (let k=0;k<3;k++) rows[offset+k]=Math.max(0,Math.min(255,color[k]));
        }
        return Buffer.concat([Buffer.from('89504e470d0a1a0a','hex'),chunk('IHDR',head),
            chunk('IDAT',zlib.deflateSync(rows,solid?{level:0}:{})),chunk('IEND',Buffer.alloc(0))]);
    }
    const dir=path.join(base,'图片测试');
    fs.mkdirSync(dir,{recursive:true});
    const a=png(1440,900,(x,y)=>{
        const r=Math.hypot((x-.77)*1.6,y-.37);
        const wave=(freq,scale)=>Math.cos((x-.66)*freq)*scale;
        const glow=175*Math.exp(-4*r),sky=80*Math.exp(-8*Math.abs(y-.56));
        const peaks=wave(16,.056)+wave(40,.018)+wave(93,.006)+wave(197,.003);
        if (y>.89+.06*Math.cos(8*x)-.14*x+peaks*.23) return [6,24,38];
        if (y>.83-.06*Math.sin(12*x)+peaks*.5-.18*x) return [9,65,87];
        if (y>.45+.38*Math.sin(2.7*x)+peaks*.7) return [39,100,123];
        if (y>.59-.07*Math.sin(9*x)+peaks) return [69,141,165];
        if (r<.083) return [255,245,198];
        if (Math.sin(2211*x+167*y)*Math.cos(813*y)>.998 && y<.3) return [206,251,255];
        return [21+glow+sky,43+1.15*glow+sky+90*y,112+.53*glow+65*y];
    });
    const images=[a,png(48,48,()=>[190,24,58]),png(48,48,()=>[8,230,215])];
    fs.writeFileSync(path.join(dir,'0.png'),'not an image');
    for(const [i,file] of ['1.png','2.png','10.png'].entries()) fs.writeFileSync(path.join(dir,file),images[i]);
    fs.writeFileSync(path.join(dir,'ignored.svg'),'<svg/>');
    function large(){
        const folder=path.join(base,'large-slide-test');
        fs.mkdirSync(folder,{recursive:true});
        fs.writeFileSync(path.join(folder,'1.png'),images[1]);
        fs.writeFileSync(path.join(folder,'2.png'),png(1024,516,[8,230,215]));
        fs.writeFileSync(path.join(folder,'3.png'),png(2180,3750,[244,218,22]));
        return folder;
    }
    return {dir,large,images:images.map(b=>b.toString('base64').slice(-80))};
}
const cfg=()=>vscode.workspace.getConfiguration('kwon.background');
const set=(key,value)=>cfg().update(key,value,vscode.ConfigurationTarget.Global);
const fades=()=>inspect(()=>{
    const result=[];
    for(const host of document.querySelectorAll('.monaco-workbench > .monaco-grid-view,.part.editor .editor-container')){
        for(const pseudo of ['::before','::after']){
            const style=getComputedStyle(host,pseudo);
            if(!style.backgroundImage.includes('data:image/')) continue;
            result.push({scope:host.classList.contains('editor-container')?'editor':'workbench',
                ms:Math.round(parseFloat(style.transitionDuration)*1000),opacity:Number(style.opacity),
                pointer:style.pointerEvents,foreground:getComputedStyle(host).opacity});
        }
    }
    return result;
});
async function middle(scope,ms) {
    const [frame]=await waitFor(fades,a=>a.length===1 && a[0].opacity>.2 && a[0].opacity<.85);
    assert.equal(frame.scope,scope);
    assert.equal(frame.ms,ms);
    assert.equal(frame.pointer,'none');
    assert.equal(frame.foreground,'1');
    return frame;
}
const state=()=>inspect(()=>[...document.querySelectorAll('.part.editor .editor-container .monaco-editor .editor-scrollable')]
    .filter(el=>el.offsetHeight>0 && el.offsetWidth>0).map(el=>{
        const local=getComputedStyle(el.closest('.editor-container'));
        const image=local.backgroundImage==='none'?getComputedStyle(el.closest('.part.editor').parentElement):local;
        const paper=el.querySelector('.lines-content');
        const code=el.querySelector('.view-lines');
        return {pic:image.backgroundImage.slice(-82,-2),opacity:image.getPropertyValue('--kwon-image-opacity')?.trim(),
            fit:image.backgroundSize.split(', ').at(-1),text:getComputedStyle(code).opacity,
            base:getComputedStyle(paper).backgroundColor,width:el.offsetWidth,height:el.offsetHeight};
    }));
// Sample the first RGB pixel of small blank patches in the real compositor.
async function pixels(){
    const points=await inspect(()=>['.part.sidebar','.part.editor','.part.panel .xterm-screen','.part.statusbar','.part.panel > .title'].map(selector=>{
        const node=document.querySelector(selector);
        if (!node) return null;
        const r=node.getBoundingClientRect();
        if (node.classList.contains('title')) {
            return {x:Math.floor(r.left+r.width*.47),y:Math.floor(r.top+r.height/2)};
        }
        return {x:Math.floor(r.left+r.width*.67),y:Math.floor(r.top+r.height*.72)};
    }));
    return sampleColors(points);
}
async function sampleColors(points) {
    const colors=[];
    for (const point of points) {
        assert.ok(point,'Expected visible panel');
        const shot=await call('Page.captureScreenshot',{format:'png',clip:{...point,width:4,height:4,scale:1}});
        const png=Buffer.from(shot.data,'base64');
        const offset=png.indexOf('IDAT');
        assert.ok(offset>0 && [2,6].includes(png[25]));
        const chunks=[];
        for(let i=8;i+12<=png.length;){
            const size=png.readUInt32BE(i);
            if(png.toString('ascii',i+4,i+8)==='IDAT') chunks.push(png.subarray(i+8,i+8+size));
            i+=size+12;
        }
        const scan=require('node:zlib').inflateSync(Buffer.concat(chunks));
        colors.push(scan.toString('hex',1,4));
    }
    return colors;
}
async function outputStrip() {
    const bar=await inspect(()=>{
        const node=document.querySelector('.part.panel > .title');
        const r=node.getBoundingClientRect();
        const s=getComputedStyle(node);
        return {image:s.backgroundImage,base:s.backgroundColor,
            active:node.querySelector('.action-item.checked')?.innerText,
            filter:node.querySelector('.monaco-inputbox')?.offsetWidth,
            clip:{x:Math.ceil(r.left),y:Math.ceil(r.top-14),width:Math.floor(r.width),
                  height:Math.ceil(r.height+45),scale:1},
            sample:{x:Math.floor(r.left+r.width*.47),y:Math.floor(r.top+r.height/2)}};
    });
    assert.equal(bar.image,'none');
    assert.equal(bar.base,'rgba(0, 0, 0, 0)');
    assert.ok(bar.active && bar.filter>0);
    const [pixel]=await sampleColors([bar.sample]);
    return {pixel,active:bar.active,clip:bar.clip};
}
const areas=()=>inspect(()=>Object.fromEntries(Array.from(document.querySelectorAll('.monaco-workbench .part'))
    .filter(el=>el.offsetWidth>0 && el.offsetHeight>0).map(el=>{
        const s=getComputedStyle(el.parentElement);
        return [el.classList.item(1),s.backgroundAttachment.includes('fixed') && s.backgroundImage.includes('data:image/')];
    })));
async function picker(dir,cancel=false) {
    const selected=command('kwon.background.chooseFolder');
    const value=()=>inspect(()=>{
        const field=Array.from(document.querySelectorAll('.quick-input-widget input')).find(x=>x.offsetWidth && x.type==='text');
        if (field) { field.focus(); return field.value; }
    });
    await waitFor(value,x=>typeof x==='string' && x.length>0);
    await sleep(500);
    const key=async (key,code,windowsVirtualKeyCode,modifiers=0)=>{
        const event={key,code,windowsVirtualKeyCode,modifiers};
        await call('Input.dispatchKeyEvent',{type:'rawKeyDown',...event});
        await call('Input.dispatchKeyEvent',{type:'keyUp',...event});
    };
    if (cancel) await key('Escape','Escape',27);
    else {
        await key('a','KeyA',65,2);
        await call('Input.insertText',{text:dir+path.sep});
        await sleep(650);
        assert.equal(path.resolve(await value()).toLowerCase(),dir.toLowerCase());
        await key('Enter','Enter',13);
    }
    let timeout;
    try {
        await Promise.race([selected,new Promise((_,reject)=>{
            timeout=setTimeout(()=>reject(Error('Picker did not close')),5000);
        })]);
    } finally {clearTimeout(timeout);}
}
// A Settings search bypasses the parent group which used to throw in the
// label renderer. Exercise the real table of contents and detect stale rows.
async function checkSettings(dir){
    async function click(point){
        const {x,y}=point;
        await call('Input.dispatchMouseEvent',{type:'mouseMoved',x,y});
        for(const type of ['mousePressed','mouseReleased'])
            await call('Input.dispatchMouseEvent',{type,x,y,button:'left',clickCount:1});
        await sleep(350);
    }
    async function group(name){
        const target=await waitFor(async()=>{
            const rows=await inspect(()=>[...document.querySelectorAll('.settings-toc-container .monaco-list-row')].map(el=>{
                const r=el.getBoundingClientRect();
                return {name:el.innerText.trim().split('\n')[0],x:r.left+r.width*.5,y:r.top+r.height/2};
            }));
            return rows.find(r=>r.name===name);
        },Boolean);
        await click(target);
    }
    async function checkRows(first){
        const rows=await inspect(()=>[...document.querySelectorAll('.settings-tree-container .monaco-list-rows > .monaco-list-row')]
            .filter(el=>el.offsetHeight).map(el=>{
                const r=el.getBoundingClientRect();
                return {key:el.querySelector('[data-key]')?.dataset.key,top:r.top,bottom:r.bottom};
            }).sort((a,b)=>a.top-b.top));
        assert.equal(rows.find(r=>r.key)?.key,first);
        for(let i=1;i<rows.length;i++)
            assert.ok(rows[i-1].bottom<=rows[i].top+1,'Settings overlap '+JSON.stringify(rows.slice(i-1,i+1)));
        report.checks.push({first,rows:rows.length,overlaps:0});
    }
    await command('workbench.action.closePanel');
    await set('enabled',false);
    await set('folder',dir);
    await set('order','sequence');
    await set('fit','contain');
    await set('scope','workbench');
    await set('opacity',70);
    await set('intervalSeconds',30);
    await set('enabled',true);
    try{
        await command('workbench.action.openSettings');
        await sleep(900);
        await group('Extensions');
        await group('Kwon C++ AST / IFC');
        await group('Kwon 背景');
        await checkRows('kwon.background.enabled');
        await group('Kwon 代码分析');
        await checkRows('kwon.cpp.buildDirectory');
        await group('Kwon 背景');
        const point=await inspect(()=>{
            const r=document.querySelector('[data-key="kwon.background.opacity"] input').getBoundingClientRect();
            return {x:r.left+10,y:r.top+10};
        });
        await click(point);
        for (const value of [25,70]){
            await set('opacity',value);
            await sleep(350);
            await checkRows('kwon.background.enabled');
        }
        const clip=await inspect(()=>{
            const r=document.querySelector('.settings-editor').getBoundingClientRect();
            return {x:Math.ceil(r.left),y:Math.ceil(r.top),width:Math.floor(r.width),
                height:Math.floor(r.height),scale:1};
        });
        const png=await call('Page.captureScreenshot',{format:'png',clip});
        fs.writeFileSync(path.join(base,'kwon-settings.png'),Buffer.from(png.data,'base64'));
        await command('kwon.background.next');
        await sleep(500);
        await checkRows('kwon.background.enabled');
        await set('enabled',false);
        await sleep(450);
        await checkRows('kwon.background.enabled');
    }finally{
        await set('enabled',false);
        await command('workbench.action.closeActiveEditor');
    }
}
const settingsOnly=process.env.KWON_SETTINGS_ONLY==='1';
exports.run=async function(){
    try{
        await connect();
        await call('Emulation.setFocusEmulationEnabled',{enabled:true});
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension=ext.packageJSON.version;
        const doc=await vscode.workspace.openTextDocument(path.join(root,'lesson63_audio_review_desk/llvm/main.cpp'));
        const editor=await vscode.window.showTextDocument(doc,{preview:false});
        await command('workbench.action.closeAuxiliaryBar');
        await command('notifications.clearAll');
        const {dir,images,large}=pictures();
        if(settingsOnly) return await checkSettings(dir);
        const theme=()=>vscode.workspace.getConfiguration('workbench').get('colorTheme');
        await vscode.workspace.getConfiguration('workbench').update('colorTheme','Kwon Tide',true);
        const original=theme();
        await vscode.workspace.getConfiguration('files').update('simpleDialog.enable',true,true);
        for (const key of ['enabled','folder','intervalSeconds','transitionMs','order','fit','opacity','scope']) await set(key,undefined);
        assert.equal(cfg().get('enabled'),false);
        assert.equal(cfg().get('transitionMs'),800);
        await command('workbench.action.closePanel');
        await sleep(1200);
        const off=await waitFor(state,a=>a.length===1 && !a[0].opacity);
        report.checks.push({off});
        await picker(dir,true);
        assert.equal(cfg().get('folder'),'');
        assert.equal(cfg().get('enabled'),false);
        await set('opacity',36);
        await set('intervalSeconds',0);
        await picker(dir);
        assert.equal(cfg().get('folder').toLowerCase(),dir.toLowerCase());
        assert.equal(cfg().get('enabled'),true);
        const matches=(n,opacity='0.36',fit='cover',count=1)=>a=>a.length===count &&
            a.every(s=>s.pic===images[n] && s.opacity===opacity && s.fit===fit &&
            s.base==='rgba(0, 0, 0, 0)' && s.text==='1');
        const shown=await waitFor(state,matches(0));
        report.checks.push({selected:shown});
        editor.selection=new vscode.Selection(12,4,12,4);
        await sleep(650);
        await command('notifications.clearAll');
        const termWrite=new vscode.EventEmitter();
        const term=vscode.window.createTerminal({name:'Kwon preview',pty:{
            onDidWrite:termWrite.event,open(){termWrite.fire('Kwon     C++ 23     ·     0 errors    0 warnings\r\n');},close(){}
        }});
        term.show(true);
        await sleep(950);
        const parts=await areas();
        report.checks.push({parts});
        for (const key of ['titlebar','sidebar','activitybar','editor','panel','statusbar']) assert.equal(parts[key],true,key);
        await shot('kwon-background');
        const painted=await pixels();
        await command('kwon.background.toggle');
        await waitFor(areas,o=>Object.values(o).every(v=>!v));
        await sleep(450);
        const plain=await pixels();
        report.checks.push({painted,plain});
        await command('kwon.background.toggle');
        await waitFor(state,matches(0));
        await waitFor(areas,o=>o.panel && o.sidebar);
        report.checks.push({solid:await inspect(()=>{
            const bg=new Set();
            for(const item of document.querySelectorAll('.monaco-workbench .part *')){
                if(item.offsetWidth<55 || item.offsetHeight<20) continue;
                const style=getComputedStyle(item);
                if (style.backgroundColor.startsWith('rgba(')) continue;
                bg.add(item.tagName+'.'+String(item.className).slice(0,64));
            }
            return [...bg];
        })});
        report.checks.push({terminal:await inspect(()=>{
            const result=[];
            for(let el=document.querySelector('.xterm-screen canvas') ?? document.querySelector('.xterm-screen');el && !el.classList.contains('monaco-workbench');el=el.parentElement){
                const s=getComputedStyle(el);
                if (el.tagName==='CANVAS'||s.mixBlendMode!=='normal'||s.isolation!=='auto'||s.transform!=='none'||el.classList.contains('content'))result.push([el.tagName,el.className,s.mixBlendMode,s.isolation,s.transform]);
            }
            return result;
        })});
        await command('kwon.background.next');
        await waitFor(state,matches(1));
        await waitFor(fades,a=>a.length===0);
        await sleep(400);
        const red=await pixels();
        report.checks.push({red});
        for(let k=0;k<plain.length;k++) assert.ok(parseInt(red[k].slice(0,2),16)>parseInt(plain[k].slice(0,2),16)+25,'pixel '+k);
        await command('workbench.action.output.toggleOutput');
        await sleep(650);
        const redStrip=await outputStrip();
        assert.equal(redStrip.pixel,red.at(-1));
        // The narrow gutter beside the code editor should never show an
        // unshaded image, even while the pane backgrounds are changing.
        const gutter=await inspect(()=>{
            const pane=document.querySelector('.part.editor');
            const r=pane.getBoundingClientRect();
            if(r.left-pane.parentElement.getBoundingClientRect().left>=3)
                return {x:Math.floor(r.left-3),y:Math.floor(r.top+r.height*.8)};
        });
        const sampleGutter=async()=>gutter?(await sampleColors([gutter]))[0]:null;
        const before=await sampleGutter();
        await command('kwon.background.next');
        const manual=await middle('workbench',800);
        const midStrip=await outputStrip();
        const during=await sampleGutter();
        await waitFor(state,matches(2));
        await waitFor(fades,a=>a.length===0);
        await sleep(350);
        const tealStrip=await outputStrip();
        assert.notEqual(tealStrip.pixel,redStrip.pixel);
        const green=s=>parseInt(s.pixel.slice(2,4),16);
        report.checks.push({manual,output:tealStrip.active,redStrip:redStrip.pixel,midStrip:midStrip.pixel,tealStrip:tealStrip.pixel});
        assert.ok(green(redStrip)<green(midStrip) && green(midStrip)<green(tealStrip));
        if(gutter){
            const after=await sampleGutter();
            report.checks.push({gutter:[before,during,after]});
            for(const i of [0,2,4]){
                const channel=rgb=>parseInt(rgb.slice(i,i+2),16);
                assert.ok(channel(during)<=Math.max(channel(before),channel(after))+2);
            }
        }
        await command('kwon.background.next');
        await waitFor(state,matches(0));
        await waitFor(fades,a=>a.length===0);
        await sleep(400);
        const strip=await call('Page.captureScreenshot',{format:'png',clip:tealStrip.clip});
        fs.writeFileSync(path.join(base,'kwon-output.png'),Buffer.from(strip.data,'base64'));
        term.dispose();
        termWrite.dispose();
        await command('workbench.action.closePanel');
        await set('scope','editor');
        await waitFor(state,matches(0));
        await waitFor(areas,o=>Object.values(o).every(v=>!v));
        await set('transitionMs',1200);
        await command('kwon.background.next');
        report.checks.push({editorOnly:await middle('editor',1200)});
        await waitFor(state,matches(1));
        await command('kwon.background.next');
        await waitFor(state,matches(2));
        report.checks.push({interrupted:await middle('editor',1200)});
        await command('kwon.background.toggle');
        await waitFor(fades,a=>a.length===0);
        await sleep(1400);
        assert.deepEqual(await fades(),[]);
        assert.ok((await state()).every(s=>!s.opacity));
        await set('scope','workbench');
        await command('kwon.background.toggle');
        await waitFor(areas,o=>o.editor && o.sidebar && o.statusbar);
        await waitFor(state,matches(0));
        await command('kwon.background.next');
        await waitFor(state,matches(1));
        await set('opacity',21);
        await set('fit','contain');
        await waitFor(state,matches(1,'0.21','contain'));
        await set('intervalSeconds',5);
        report.checks.push({timed:await middle('workbench',1200)});
        await waitFor(state,matches(2,'0.21','contain'),48);
        report.checks.push('manual, opacity, contain, 5s timed rotation');
        await set('intervalSeconds',0);
        await set('transitionMs',0);
        await set('order','shuffle');
        await sleep(350);
        const order=[2];
        for (let i=0;i<7;i++){
            await command('kwon.background.next');
            const next=await waitFor(state,s=>s.length===1 && images.includes(s[0].pic) && images.indexOf(s[0].pic)!==order.at(-1));
            assert.deepEqual(await fades(),[]);
            order.push(images.indexOf(next[0].pic));
        }
        report.checks.push({shuffle:order});
        assert.equal(new Set(order.slice(0,3)).size,3);
        assert.equal(new Set(order.slice(3,6)).size,3);
        const n=order.at(-1);
        const target=path.join(base,'editor-rows.txt');
        fs.writeFileSync(target,Array.from({length:5000},(_,i)=>'Test '+i).join('\n'));
        const other=await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(target),{viewColumn:vscode.ViewColumn.Beside});
        await waitFor(state,matches(n,'0.21','contain',2));
        other.revealRange(new vscode.Range(3867,0,3867,2),vscode.TextEditorRevealType.InCenter);
        await sleep(500);
        assert.ok(other.visibleRanges[0].start.line>3000);
        await waitFor(state,matches(n,'0.21','contain',2));
        await command('workbench.action.closeActiveEditor');
        await command('workbench.action.files.newUntitledFile');
        const untitled=vscode.window.activeTextEditor;
        assert.ok(untitled.document.isUntitled);
        await waitFor(state,matches(n,'0.21','contain'));
        await untitled.edit(b=>b.insert(new vscode.Position(0,0),'abc\n'.repeat(200)));
        await waitFor(state,matches(n,'0.21','contain'));
        await command('undo');
        await waitFor(()=>untitled.document.getText(),x=>x==='');
        await command('workbench.action.closeActiveEditor');
        await vscode.window.showTextDocument(doc,{preview:false});
        report.checks.push('split, scroll, empty document, edit and undo');
        await set('opacity',0);
        await waitFor(state,s=>s.length===1 && s[0].base===off[0].base && !s[0].opacity);
        await set('folder',path.join(dir,'1.png'));
        await set('opacity',12);
        await waitFor(state,matches(0,'0.12','contain'));
        await command('kwon.background.next');
        await waitFor(state,matches(0,'0.12','contain'));
        const wb=vscode.workspace.getConfiguration('workbench');
        await wb.update('colorTheme','Light 2026',true);
        await waitFor(()=>inspect(()=>document.querySelector('.monaco-workbench').classList.contains('vs')),x=>x);
        await waitFor(state,matches(0,'0.12','contain'));
        await wb.update('colorTheme',original,true);
        await waitFor(()=>inspect(()=>document.querySelector('.monaco-workbench').classList.contains('vs-dark')),x=>x);
        await waitFor(state,matches(0,'0.12','contain'));
        await command('workbench.action.closeActiveEditor');
        await waitFor(areas,o=>o.editor && o.sidebar && o.statusbar);
        await vscode.window.showTextDocument(doc,{preview:false});
        await waitFor(state,matches(0,'0.12','contain'));
        report.checks.push('theme change, no document, reopen');
        const point=new vscode.Position(6,24);
        const targets=await command('vscode.executeDefinitionProvider',doc.uri,point);
        assert.deepEqual(targets.map(t=>[path.basename((t.uri||t.targetUri).fsPath),
            (t.range||t.targetSelectionRange).start.line+1]),[['engine.cppm',232]]);
        report.checks.push('single image, opacity zero, C++ constructor F12');
        await set('enabled',false);
        await set('order','sequence');
        await set('opacity',70);
        await set('transitionMs',800);
        await set('folder',large());
        await set('enabled',true);
        await waitFor(state,matches(1,'0.7','contain'));
        const sample=await inspect(()=>({x:Math.floor(innerWidth/2),y:Math.floor(innerHeight*.78)}));
        const color=async()=>(await sampleColors([sample]))[0];
        const rgb=hex=>[0,2,4].map(i=>parseInt(hex.slice(i,i+2),16));
        for(const target of ['cyan','yellow','red']){
            const start=await color(),frames=[start];
            await command('kwon.background.next');
            const until=Date.now()+1700;
            do{
                frames.push(await color());
                await sleep(20);
            }while(Date.now()<until);
            const last=frames.at(-1),[r,g,b]=rgb(last);
            report.checks.push({target,start,last,frames:frames.length,colors:new Set(frames).size});
            assert.ok(new Set(frames).size>3,'Missing intermediate frames');
            assert.ok(frames.every(f=>Math.max(...rgb(f))>65),'Blank transition frame');
            assert.ok(target==='cyan'?g>120 && b>120 && r<60:
                target==='yellow'?r>120 && g>120 && b<60:r>100 && g<60 && b<90,'Unexpected final color '+last);
        }
        await command('kwon.background.toggle');
        const after=await waitFor(state,s=>s.length===1 && s[0].base===off[0].base && !s[0].opacity);
        assert.equal(theme(),original);
        assert.equal(cfg().get('enabled'),false);
        report.checks.push({restored:after,theme:original});
    }catch(e){
        if(socket?.readyState===1) await shot('kwon-failed').catch(()=>{});
        report.error=String(e.stack??e);
        throw e;
    }finally{
        if(socket)socket.close();
        fs.writeFileSync(path.join(base,settingsOnly?'kwon-settings.json':'background.json'),JSON.stringify(report,null,2));
    }
};
