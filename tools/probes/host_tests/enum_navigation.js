'use strict';
// Run in the isolated extension host, on copies of the interface sources.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../build/mkvoc_type_probe');
const report = path.join(root,'vscode/enum_navigation.json');
const open = file => vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,file)));

function at(doc,needle,delta=0) {
    const start = doc.getText().indexOf(needle);
    assert.ok(start>=0);
    return doc.positionAt(start+delta);
}

async function targets(doc,pos,kind='Definition') {
    const hits = await vscode.commands.executeCommand('vscode.execute'+kind+'Provider',doc.uri,pos);
    return hits.map(h=>{
        const p = (h.range || h.targetRange).start;
        return [(h.uri || h.targetUri).fsPath,p.line+1,p.character+1];
    });
}

async function tokenAt(doc,pos) {
    const cmd = 'vscode.provideDocumentSemanticTokens';
    const legend = await vscode.commands.executeCommand(cmd+'Legend',doc.uri);
    const {data} = await vscode.commands.executeCommand(cmd,doc.uri);
    let line = 0, col = 0;
    for (let i=0;i<data.length;i+=5) {
        line += data[i];
        col = (data[i] ? 0 : col)+data[i+1];
        if (line===pos.line && col===pos.character) return legend.tokenTypes[data[i+3]];
    }
}

exports.run = async function() {
    const result = {vscode:vscode.version};
    let api;
    const name = 'RvcTrainStage';
    const target = path.resolve(root,'../../../mkvoc/code/backend/training/torch/rvc/rvc_api.ixx');
    try {
        assert.equal(vscode.workspace.getConfiguration('files').get('autoSave'),'off');
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        result.extension = ext.packageJSON.version;
        const desktop = await open('entry/desktop_state.ixx');
        const pos = at(desktop,'deque<'+name+'>',6);
        assert.equal(pos.line,29);
        const jump = () => targets(desktop,pos);
        result.closed = await jump();
        assert.deepEqual(result.closed,[[target,9,12]]);
        const hovers = await vscode.commands.executeCommand('vscode.executeHoverProvider',desktop.uri,pos);
        result.hover = hovers.flatMap(h=>h.contents.map(c=>c.value || c)).join('\n');
        assert.match(result.hover,/voc::RvcTrainStage/);
        result.token = await tokenAt(desktop,pos);
        assert.equal(result.token,'enum');
        const workflows = await open('llvm/workflows_api.ixx');
        const qualifier = at(workflows,name+'::All');
        const value = qualifier.translate(0,name.length+2);
        assert.deepEqual(await targets(workflows,qualifier),[[target,9,12]]);
        result.value = await targets(workflows,value);
        assert.deepEqual(result.value,[[target,9,28]]);
        result.references = await targets(desktop,pos,'Reference');
        assert.equal(result.references.filter(r=>r[0]===workflows.uri.fsPath).length,4);
        api = await open('entry/rvc_api.ixx');
        assert.ok(!api.isDirty);
        const insert = new vscode.WorkspaceEdit();
        insert.insert(api.uri,new vscode.Position(0,0),'\n');
        assert.ok(await vscode.workspace.applyEdit(insert));
        result.moved = await jump();
        assert.deepEqual(result.moved,[[api.uri.fsPath,10,12]]);
        assert.deepEqual(await targets(workflows,value),[[api.uri.fsPath,10,28]]);
        const rename = new vscode.WorkspaceEdit();
        rename.insert(api.uri,at(api,name,name.length),'Renamed');
        assert.ok(await vscode.workspace.applyEdit(rename));
        result.renamed = await jump();
        assert.deepEqual(result.renamed,[]);
        assert.deepEqual(await targets(workflows,value),[]);
        result.ok = true;
    } catch(e) {
        result.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(report,JSON.stringify(result,null,2));
        if (api?.isDirty) {
            await vscode.window.showTextDocument(api);
            await vscode.commands.executeCommand('workbench.action.files.revert');
        }
    }
};
