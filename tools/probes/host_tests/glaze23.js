'use strict';
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const vscode = require('vscode');
const base = path.resolve(__dirname,'../../build/glaze23');
const root = path.resolve('C:/Cpp_Libs/llvm/glaze-43b175e7446862b84ed07b2e5f5138433777680e');
const reference = JSON.parse(fs.readFileSync(path.join(base,'reference.json'),'utf8'));

exports.run = async function() {
    const start = Date.now();
    const report = {vscode:vscode.version,queries:[],hovers:[]};
    try {
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension = ext.packageJSON.version;
        const docs = new Map();
        for (const f of reference.documents) {
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,f)));
            assert.equal(doc.languageId,'cpp');
            docs.set(f,doc);
        }
        report.documents = docs.size;
        for (const row of reference.cases) {
            const [file,line,col,name] = row.site;
            const rec = {site:row.site,hits:[]};
            report.queries.push(rec);
            if (!Object.keys(row.targets).length) continue;
            const doc = docs.get(file);
            const p = new vscode.Position(line-1,col-1);
            assert.equal(doc.lineAt(p).text.slice(p.character,p.character+name.length),name);
            const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,p);
            rec.hits = hits.map(h=>{
                const pos = (h.range||h.targetRange).start;
                return [path.relative(root,(h.uri||h.targetUri).fsPath).split(path.sep).join('/'),pos.line+1,pos.character+1];
            });
            if (row.targets.noExplicitArgs) {
                const h = await vscode.commands.executeCommand('vscode.executeHoverProvider',doc.uri,p);
                report.hovers.push([row.site,h.flatMap(x=>x.contents.map(t=>t.value||String(t)))]);
            }
            if (report.queries.length%250===0) {
                fs.writeFileSync(path.join(base,'host-progress.json'),JSON.stringify({n:report.queries.length,ms:Date.now()-start}));
            }
        }
    } catch (e) {
        report.error = String(e.stack);
        throw e;
    } finally {
        report.ms = Date.now()-start;
        fs.writeFileSync(path.join(base,'host-compiler.json'),JSON.stringify(report,null,1));
    }
};
