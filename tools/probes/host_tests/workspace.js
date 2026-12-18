'use strict';
// Real VS Code providers on isolated fixtures. Never write into an original project.
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const vscode=require('vscode');
const repo=path.resolve(__dirname,'../..');
const root=path.join(repo,'build/mkui_type_probe/workspace-host');
const session=path.join(root,'workspace');
const source=path.resolve(repo,'../mkui_learn/samples');
exports.run=async function() {
    const report={vscode:vscode.version,checks:[]};
    try {
        const extension=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await extension.activate();
        report.version=extension.packageJSON.version;
        const dir=fs.mkdtempSync(path.join(session,'tests-'));
        const open=async file=>vscode.workspace.openTextDocument(vscode.Uri.file(file));
        const marker=(d,w)=> {
            const i=d.getText().indexOf(w);
            assert.ok(i>=0,w);
            return d.positionAt(i+Math.min(1,w.length-1));
        };
        const def=async(d,w,f,line=1)=>{
            const hits=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',d.uri,marker(d,w));
            const actual=hits.map(h=>[(h.uri||h.targetUri).fsPath.toLowerCase(),(h.range||h.targetSelectionRange).start.line+1]);
            assert.deepEqual(actual,f?[[f.toLowerCase(),line]]:[],w+' '+JSON.stringify(actual));
            report.checks.push({file:d.fileName,word:w,actual});
        };
        const docs={};
        for (const n of [46,47,63]) {
            const lesson=fs.readdirSync(source).find(f=>f.startsWith('lesson'+n+'_'));
            const dst=path.join(dir,lesson);
            fs.cpSync(path.join(source,lesson),dst,{recursive:true});
            docs[n]=await open(path.join(dst,'llvm/main.cpp'));
        }
        const d=docs[63];
        const src=path.dirname(d.fileName);
        const dest=path.join(src,'windows/history.cppm');
        await vscode.window.showTextDocument(d);
        await def(d,'desk.history',dest);
        await def(d,'desk.messages',path.join(src,'domain/messages.cppm'));
        await def(d,'desk.studio',path.join(src,'windows/studio.cppm'));
        await def(d,'History',dest,7);
        await def(d,'Studio',path.join(src,'windows/studio.cppm'),7);
        await open(path.join(src,'ui/history.cppm'));
        const u=await open(path.join(src,'ui/root.cppm'));
        await def(u,':history',path.join(src,'ui/history.cppm'));
        for (const n of [46,47]) await def(docs[n],'WorkbenchWindow',path.join(path.dirname(docs[n].fileName),'workbench.cppm'),n===46?20:33);
        const outline=await vscode.commands.executeCommand('vscode.executeDocumentSymbolProvider',d.uri);
        assert.ok(outline.some(s=>s.name.includes('main')));
        const hover=await vscode.commands.executeCommand('vscode.executeHoverProvider',d.uri,marker(d,'History'));
        assert.ok(hover.length);
        const tokens=await vscode.commands.executeCommand('vscode.provideDocumentSemanticTokens',d.uri);
        assert.ok(tokens && tokens.data.length);
        const list=await vscode.commands.executeCommand('vscode.executeCompletionItemProvider',d.uri,new vscode.Position(3,12));
        assert.ok(list.items.some(i=>i.label==='desk.history'));
        const refs=await vscode.commands.executeCommand('vscode.executeReferenceProvider',d.uri,marker(d,'desk.history'));
        assert.ok(refs.some(r=>r.uri.fsPath===d.fileName));
        report.features={outline:outline.length,hover:hover.length,semantic:tokens.data.length/5,
            completion:list.items.map(i=>i.label).slice(0,8),references:refs.length};
        const late=path.join(dir,'late','src');
        fs.mkdirSync(late,{recursive:true});
        fs.writeFileSync(path.join(late,'main.cpp'),'import graph;\nPart obj;\n#include "a.h"\n');
        const main=await open(path.join(late,'main.cpp'));
        const section=path.join(late,'sub');
        await def(main,'graph');
        fs.mkdirSync(section);
        const part=path.join(section,'part.cppm');
        fs.writeFileSync(part,'export module graph;\nexport struct Part{};\n');
        await def(main,'graph',part);
        await def(main,'Part',part,2);
        fs.writeFileSync(part,'\nexport module graph;\nexport struct Part{};\n');
        await def(main,'Part',part,3);
        fs.writeFileSync(path.join(late,'a.h'),'#pragma once\n');
        await def(main,'a.h',path.join(late,'a.h'));
        await vscode.window.showTextDocument(d);
        const editor=vscode.window.activeTextEditor;
        editor.selection=new vscode.Selection(marker(d,'desk.history'),marker(d,'desk.history'));
        await vscode.commands.executeCommand('kwon.cpp.goToDefinition');
        for (let i=0;i<60 && vscode.window.activeTextEditor?.document.fileName!==dest;i++)
            await new Promise(resolve=>setTimeout(resolve,50));
        assert.equal(vscode.window.activeTextEditor.document.fileName,dest);
        report.actualF12=dest;
    } catch(e) {
        report.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(root,'report.json'),JSON.stringify(report,null,2));
    }
};
