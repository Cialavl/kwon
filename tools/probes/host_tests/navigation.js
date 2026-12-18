'use strict';
// Isolated extension host. Edits stay in memory on the copied sources.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../build/mkvoc_type_probe');
const file = name => vscode.Uri.file(path.join(root,'entry',name));
const open = name => vscode.workspace.openTextDocument(file(name));
const report = path.join(root,'vscode/navigation_results.json');

function locate(doc,token,offset=0) {
    const start = doc.getText().indexOf(token);
    assert.ok(start>=0,token);
    return doc.positionAt(start+offset);
}

async function locations(doc,token,offset,kind='Definition') {
    const hits = await vscode.commands.executeCommand('vscode.execute'+kind+'Provider',
        doc.uri,locate(doc,token,offset));
    return hits.map(h=>{
        const p = (h.range || h.targetRange).start;
        return [path.basename((h.uri || h.targetUri).fsPath),p.line+1,p.character+1];
    }).sort();
}

async function templateChecks(tasks,cpp,result) {
    const text = tasks.getText();
    const first = text.indexOf('submit(Work work)');
    const body = text.indexOf('{',first);
    const next = text.indexOf('void cancel()',body);
    assert.ok(first>=0 && body>first && next>body);
    const edit = new vscode.WorkspaceEdit();
    // Split the existing inline member, renaming both template parameters.
    edit.replace(tasks.uri,new vscode.Range(tasks.positionAt(body),tasks.positionAt(next)),';\n\n    ');
    const implementation = 'module voc.tasks.tasks;\nimport std;\nextern "C++" {\nnamespace voc::tasks {\n'+
        'template<typename Result>\ntemplate<class Job>\nvoid Latest<Result>::submit(Job work) '+
        text.slice(body,next)+'\n}\n}\n';
    edit.replace(cpp.uri,new vscode.Range(cpp.positionAt(0),cpp.positionAt(cpp.getText().length)),implementation);
    assert.ok(await vscode.workspace.applyEdit(edit));
    assert.ok(tasks.isDirty && cpp.isDirty);
    const decl = 'submit(Work work)', def = 'submit(Job work)';
    const expected = (doc,name) => {
        const pos = locate(doc,name);
        return [[path.basename(doc.uri.fsPath),pos.line+1,pos.character+1]];
    };
    result.templates = {forward:await locations(tasks,decl,2),reverse:await locations(cpp,def,2)};
    assert.deepEqual(result.templates.forward,expected(cpp,def));
    assert.deepEqual(result.templates.reverse,expected(tasks,decl));
    const change = new vscode.WorkspaceEdit();
    change.insert(cpp.uri,locate(cpp,'Job work',3),'&&');
    assert.ok(await vscode.workspace.applyEdit(change));
    result.templates.changed = await locations(tasks,decl,2);
    assert.deepEqual(result.templates.changed,[]);
}

async function importedChecks(result) {
    const lesson = await vscode.workspace.openTextDocument(
        vscode.Uri.file(path.resolve(root,'../tools/ifc_probe/main.cpp')));
    result.lesson = {};
    for (const call of ['setSizeOverrides(title.root()', 'setSizeOverrides(frames.root()']) {
        const hits = await locations(lesson,call,5);
        result.lesson[call] = hits;
        assert.deepEqual(hits,[['widget.cppm',366,13]]);
    }
    result.lesson.references = await locations(lesson,'setSizeOverrides(title.root()',5,'Reference');
    assert.deepEqual(result.lesson.references,[['main.cpp',56,4],['main.cpp',61,4],['widget.cppm',366,13]]);
    assert.deepEqual(await locations(lesson,'label("title"',2),[['builder.cppm',128,6]]);
}

exports.run = async function() {
    let cpp,tasks;
    const result = {vscode:vscode.version};
    try {
        assert.equal(vscode.workspace.getConfiguration('files').get('autoSave'),'off');
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        result.extension = ext.packageJSON.version;
        const main = await open('main.cpp');
        const iface = await open('application.ixx');
        const declaration = ['application.ixx',13,9];
        const definition = ['application.cpp',18,10];
        const use = ['main.cpp',51,13];
        const forward = () => locations(iface,'int run();',5);
        assert.ok(!vscode.workspace.textDocuments.some(d=>d.uri.toString()===file('application.cpp').toString()));
        result.call = await locations(main,'app.run()',5);
        assert.deepEqual(result.call,[declaration]);
        result.closed = await forward();
        assert.deepEqual(result.closed,[definition]);
        cpp = await open('application.cpp');
        assert.ok(!cpp.isDirty);
        result.open = await forward();
        assert.deepEqual(result.open,[definition]);
        result.reverse = await locations(cpp,'App::run()',6);
        assert.deepEqual(result.reverse,[declaration]);
        result.references = {};
        for (const [doc,token,offset] of [[main,'app.run()',5],[iface,'int run();',5],[cpp,'App::run()',6]]) {
            const hits = await locations(doc,token,offset,'Reference');
            result.references[token] = hits;
            assert.deepEqual(hits,[definition,declaration,use].sort());
        }
        const edit = new vscode.WorkspaceEdit();
        edit.insert(cpp.uri,locate(cpp,'int App::run()'),'// unsaved change\n');
        assert.ok(await vscode.workspace.applyEdit(edit));
        assert.ok(cpp.isDirty);
        result.moved = await forward();
        assert.deepEqual(result.moved,[['application.cpp',19,10]]);
        const rename = new vscode.WorkspaceEdit();
        rename.insert(cpp.uri,locate(cpp,'App::run()',8),'_renamed');
        assert.ok(await vscode.workspace.applyEdit(rename));
        result.renamed = await forward();
        assert.deepEqual(result.renamed,[]);
        tasks = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,'llvm/tasks.ixx')));
        assert.ok(!tasks.isDirty);
        await templateChecks(tasks,cpp,result);
        await importedChecks(result);
        result.ok = true;
    } catch (e) {
        result.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(report,JSON.stringify(result,null,2));
        for (const doc of [tasks,cpp]) {
            if (!doc?.isDirty) continue;
            await vscode.window.showTextDocument(doc);
            await vscode.commands.executeCommand('workbench.action.files.revert');
        }
    }
};
