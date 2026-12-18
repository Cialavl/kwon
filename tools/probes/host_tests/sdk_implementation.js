'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const repo = path.resolve(__dirname,'../..');
const library = path.resolve(repo,'../imgui_mk/imgui_mk');
const sdk = path.resolve(Object.keys(require('../source_roots.json'))[0],'engine.cppm');
const source = path.join(library,'modules/engine.cppm');
const implementation = path.join(library,'llvm/window_registry.cpp');
const lesson = path.resolve(repo,'../mkui_learn/samples/lesson00_empty_window/llvm/main.cpp');
const platform = path.join(library,'llvm/platform_sdl3.cpp');
const out = path.join(repo,'build/mkui_type_probe/navigation/sdk-host.json');

exports.run = async function() {
    const report = {vscode:vscode.version,rows:[]};
    try {
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.version = ext.packageJSON.version;
        const check = async (file,name,line,provider,to,expected)=>{
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(file));
            assert.equal(doc.languageId,'cpp');
            const col = doc.lineAt(line-1).text.indexOf(name+'(');
            assert.ok(col>=0);
            const hits = await vscode.commands.executeCommand(provider,doc.uri,new vscode.Position(line-1,col+1));
            const results = hits.map(h=>{
                const pos = (h.range||h.targetRange).start;
                return [(h.uri||h.targetUri).fsPath.toLowerCase(),pos.line+1,pos.character+1];
            });
            const target = fs.readFileSync(to,'utf8').split(/\r?\n/)[expected-1];
            const want = [to.toLowerCase(),expected,target.indexOf(name+'(')+1];
            report.rows.push({file,line,name,provider,results,want});
            assert.deepEqual(results,[want]);
        };
        const def = 'vscode.executeDefinitionProvider';
        const impl = 'vscode.executeImplementationProvider';
        for (const [file,name,line,decl,body] of [[lesson,'run',23,95,262],[platform,'quit',109,94,247]]) {
            await check(file,name,line,def,sdk,decl);
            await check(file,name,line,impl,implementation,body);
        }
        for (const [name,decl,body] of [['getWindow',93,187],['quit',94,247],['run',95,262]]) {
            await check(sdk,name,decl,def,implementation,body);
            await check(sdk,name,decl,impl,implementation,body);
        }
        for (const [name,decl,body] of [['quit',94,247],['run',95,262]]) {
            await check(implementation,name,body,def,source,decl);
        }
    } catch (error) {
        report.error = String(error.stack);
        throw error;
    } finally {
        fs.writeFileSync(out,JSON.stringify(report,null,2));
    }
};
