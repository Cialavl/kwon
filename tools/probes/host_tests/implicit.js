'use strict';
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const vscode=require('vscode');
const base=path.resolve(__dirname,'../../build/dev/tools/ifc_probe/navigation-host');
const root=path.join(base,'workspace');
const exec=(...a)=>vscode.commands.executeCommand(...a);
const point=(d,line,word)=>new vscode.Position(line-1,d.lineAt(line-1).text.indexOf(word)+1);
exports.run=async function(){
    const report={checks:[],version:vscode.version};
    const check=async(d,i,word,file,line,move=false)=>{
        const p=point(d,i,word);
        assert.ok(p.character>0);
        const start=Date.now();
        const results=await exec('vscode.executeDefinitionProvider',d.uri,p);
        const targets=results.map(h=>[path.basename((h.uri||h.targetUri).fsPath).toLowerCase(),
            (h.range||h.targetSelectionRange).start.line+1]);
        report.checks.push({i,word,targets,ms:Date.now()-start});
        assert.deepEqual(targets,[[file.toLowerCase(),line]]);
        if(!move)return;
        const e=await vscode.window.showTextDocument(d,{preview:false});
        e.selection=new vscode.Selection(p,p);
        await exec('kwon.cpp.goToDefinition');
        for(let k=0;k<140;k++){
            const active=vscode.window.activeTextEditor;
            if(active && path.basename(active.document.fileName).toLowerCase()===file.toLowerCase()
                    && active.selection.start.line+1===line){
                report.checks.push({navigated:file,line});
                return;
            }
            await new Promise(ok=>setTimeout(ok,50));
        }
        throw Error('F12 did not reveal '+file+' '+line);
    };
    try{
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension=ext.packageJSON.version;
        const d=await vscode.workspace.openTextDocument(path.join(root,'lesson63_audio_review_desk/llvm/main.cpp'));
        await vscode.window.showTextDocument(d,{preview:false});
        await check(d,7,'studio','engine.cppm',232,true);
        await check(d,8,'history','engine.cppm',237,true);
        await check(d,17,'studio','main.cpp',7);
        await check(d,7,'Studio','studio.cppm',7);
        const refs=await exec('vscode.executeReferenceProvider',d.uri,point(d,7,'studio'));
        assert.deepEqual(refs.map(h=>h.range.start.line+1).sort((a,b)=>a-b),[7,8,11,12,13,14,14,15,15,17]);
        report.checks.push({references:refs.length});
        const g=await vscode.workspace.openTextDocument(path.join(root,'sdk/apps/gallery/llvm/gallery_run.cpp'));
        await vscode.window.showTextDocument(g,{preview:false});
        const fn='SetUnhandledExceptionFilter';
        await check(g,38,fn,'errhandlingapi.h',74);
        const hover=await exec('vscode.executeHoverProvider',g.uri,point(g,38,fn));
        report.hover=hover.map(h=>h.contents.map(x=>x.value??String(x)));
        assert.ok(report.hover.flat().some(x=>x.includes(fn)),JSON.stringify(report.hover));
        report.checks.push({hover:fn});
        const legend=await exec('vscode.provideDocumentSemanticTokensLegend',g.uri);
        const tokens=await exec('vscode.provideDocumentSemanticTokens',g.uri);
        let row=0,col=0,kind;
        for(let i=0;i<tokens.data.length;i+=5){
            const [drow,dcol,,id]=tokens.data.slice(i,i+5);
            row+=drow;
            col=drow ? dcol : col+dcol;
            if(row===37 && col===point(g,38,fn).character-1)kind=legend.tokenTypes[id];
        }
        assert.equal(kind,'function');
        report.checks.push({token:kind});
        await check(g,39,fn,'errhandlingapi.h',74,true);
    }catch(e){
        report.error=String(e.stack);
        throw e;
    }finally{
        fs.writeFileSync(path.join(base,'report.json'),JSON.stringify(report,null,2));
    }
};
