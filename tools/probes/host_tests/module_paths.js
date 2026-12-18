'use strict';
// Exercise both directions while the other editor is closed.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../build/mkui_type_probe/navigation');
const units = ['modules/engine.cppm','llvm/window_registry.cpp'];
const declarations = [['getWindow',93,187],['quit',94,247],['run',95,262]];

exports.run = async function() {
    const side = Number(process.env.KWON_TEST_SIDE || '0');
    const report = {vscode:vscode.version,side,rows:[]};
    try {
        const extension = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await extension.activate();
        const file = path.resolve(root,units[side]);
        const to = path.resolve(root,units[1-side]);
        const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
        report.language = doc.languageId;
        assert.equal(doc.languageId,'cpp');
        for (const row of declarations) {
            const name = row[0],line = row[side+1]-1,expect = row[2-side]-1;
            const col = doc.lineAt(line).text.indexOf(name+'(');
            assert(col>=0);
            const closed = !vscode.workspace.textDocuments.some(x=>x.uri.fsPath.toLowerCase()===to.toLowerCase());
            const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,
                new vscode.Position(line,col+1));
            const results = hits.map(h=>{
                const pos = (h.range||h.targetRange).start;
                return [path.relative(root,(h.uri||h.targetUri).fsPath).split(path.sep).join('/'),pos.line+1,pos.character];
            });
            const want = [units[1-side],expect+1,fs.readFileSync(to,'utf8').split(/\r?\n/)[expect].indexOf(name+'(')];
            report.rows.push({name,closed,results,want});
        }
        for (const check of report.rows) {
            assert(check.closed);
            assert.deepEqual(check.results,[check.want]);
        }
    } catch (e) {
        report.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(root,'host-'+side+'.json'),JSON.stringify(report,null,2));
    }
};
