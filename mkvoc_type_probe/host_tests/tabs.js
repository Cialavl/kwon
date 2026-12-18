'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const root=path.resolve(__dirname,'../../../mkvoc/code');
const out=path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const command=(name,...args)=>vscode.commands.executeCommand(name,...args);
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const groups=vscode.window.tabGroups;
const tabs=()=>groups.activeTabGroup.tabs.map(t=>path.basename(t.input.uri?.fsPath||t.label));
const result={checks:[]};

async function show(file) {
    const doc=await vscode.workspace.openTextDocument(path.join(root,file));
    const editor=await vscode.window.showTextDocument(doc,{preview:false});
    await wait(250);
    return editor;
}
async function jump(file,line,word,expected,to) {
    const editor=await show(file);
    const col=editor.document.lineAt(line-1).text.indexOf(word);
    assert.ok(col>=0);
    await command('workbench.action.focusActiveEditorGroup');
    const pos=new vscode.Position(line-1,col+1);
    editor.selection=new vscode.Selection(pos,pos);
    editor.revealRange(new vscode.Range(pos,pos),vscode.TextEditorRevealType.InCenter);
    const before=tabs();
    const hits=await command('vscode.executeDefinitionProvider',editor.document.uri,pos);
    result[word]=hits.map(h=>[path.basename((h.uri||h.targetUri).fsPath),(h.range||h.targetSelectionRange).start]);
    assert.equal(hits.length,1);
    await wait(150);
    assert.deepEqual(tabs(),before,'a query should not move tabs');
    await command('kwon.cpp.goToDefinition');
    for(let i=0;i<90 && vscode.window.activeTextEditor===editor;i++) await wait(100);
    await wait(500);
    const dest=vscode.window.activeTextEditor;
    const after=tabs();
    result.checks.push({word,before,after,groupCount:groups.all.length,landed:dest?.selection.active,
        preview:groups.activeTabGroup.activeTab?.isPreview,pinned:groups.activeTabGroup.activeTab?.isPinned});
    assert.equal(groups.all.length,1);
    assert.equal(path.basename(dest.document.fileName),expected);
    assert.equal(dest.selection.active.line+1,to);
    assert.equal(after.at(-1),expected);
    assert.ok(groups.activeTabGroup.activeTab.isPreview,'external source must be a preview');
}
exports.run=async function() {
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    await ext.activate();
    result.version=ext.packageJSON.version;
    try {
        const local='app/cli/commands/separation.cpp',other='app/cli/commands/workshop.cpp';
        const torch='backend/models/torch/apollo/apollo.cpp';
        const first=await show(local);
        await show(other);
        await show(torch);
        await jump(local,42,'println','print',313);
        await command('workbench.action.keepEditor');
        await jump(torch,45,'conv1d','conv1d.h',28);
        await command('workbench.action.keepEditor');
        const project=await show('backend/inference/service/training/rvc_train_runner.cpp');
        const order=tabs();
        result.checks.push({order});
        assert.deepEqual(order.slice(-3),[path.basename(project.document.fileName),'print','conv1d.h']);
        await jump(other,53,'path','filesystem',615);
        assert.equal(first.document.isClosed,false);
        assert.deepEqual(tabs().slice(-3),['print','conv1d.h','filesystem']);
        await command('workbench.action.navigateBack');
        await wait(450);
        assert.equal(vscode.window.activeTextEditor.document.uri.fsPath,path.join(root,other));
        result.checks.push({history:true,order:tabs()});
        await jump('app/main.cpp',27,'SetConsoleOutputCP','consoleapi2.h',135);
        assert.deepEqual(tabs().slice(-3),['print','conv1d.h','consoleapi2.h']);
        assert.ok(!tabs().includes('filesystem'),'the unkept preview must be replaced');
        await command('workbench.action.pinEditor');
        await wait(300);
        assert.equal(groups.activeTabGroup.activeTab.isPinned,true);
        const pinned=tabs();
        await show(local);
        await show('app/main.cpp');
        const src=vscode.window.activeTextEditor;
        const pos=new vscode.Position(26,3);
        src.selection=new vscode.Selection(pos,pos);
        await command('kwon.cpp.goToDefinition');
        await wait(550);
        assert.equal(groups.activeTabGroup.activeTab.isPinned,true);
        assert.deepEqual(tabs(),pinned);
        result.checks.push({pinned:true,order:tabs()});
    } catch(e) {
        result.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(out,'tabs.json'),JSON.stringify(result,null,2));
    }
};
