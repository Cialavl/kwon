'use strict';
// Run only in the isolated project-only test directory.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const vscode = require('vscode');
const base = path.resolve(__dirname, '../../build/mkvoc_type_probe/functional/source-index/host');
const project = path.join(base, 'project');
exports.run = async function () {
    const report = {vscode:vscode.version, checks:[]};
    try {
        assert.equal(vscode.workspace.workspaceFolders[0].uri.fsPath.toLowerCase(), project.toLowerCase());
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension = ext.packageJSON.version;
        const doc = await vscode.workspace.openTextDocument(path.join(project,'main.cpp'));
        const setting = vscode.workspace.getConfiguration('kwon.cpp',doc.uri);
        assert.equal(setting.get('sourceOnlyNavigation'),true);
        await vscode.window.showTextDocument(doc);
        const at = (row,name)=>new vscode.Position(row,doc.lineAt(row).text.indexOf(name)+1);
        const check = async (row,name,expected)=>{
            const locations = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,at(row,name));
            const hits = locations.map(h=>[path.basename((h.uri||h.targetUri).fsPath),
                (h.range||h.targetSelectionRange).start.line+1]);
            report.checks.push({name,hits});
            assert.deepEqual(hits,expected);
        };
        await check(0,'project.hpp',[['project.hpp',1]]);
        await check(1,'outside.hpp',[]);
        await check(2,'vector',[]);
        await check(3,'field',[['project.hpp',2]]);
        const hover = await vscode.commands.executeCommand('vscode.executeHoverProvider',doc.uri,at(3,'field'));
        assert.ok(hover.some(h=>h.contents.some(t=>String(t.value||t).includes('int'))));
        report.checks.push({type:'int'});
        await check(3,'external_value',[]);
        report.ok=true;
    } catch(e) {
        report.error = String(e.stack||e);
        throw e;
    } finally {
        fs.writeFileSync(path.join(base,'report.json'),JSON.stringify(report,null,2));
    }
};
