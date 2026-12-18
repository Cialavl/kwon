'use strict';
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const repo = path.resolve(__dirname,'../..');
const source = path.resolve(repo,'../mkui_learn/samples');
// Documents in the mkvoc snapshot directory use a separate IFC session.
// Keep these copies in a normal workspace, as when opening a lesson directly.
const out = path.join(repo,'build/mkui_type_probe/learn-editor');

exports.run = async function() {
    fs.mkdirSync(out,{recursive:true});
    const report = {vscode:vscode.version,checks:[]};
    try {
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.version = ext.packageJSON.version;
        async function open(lesson, file='main.cpp') {
            const folder = fs.readdirSync(source).find(name=>name.startsWith('lesson'+lesson+'_'));
            const data = fs.readFileSync(path.join(source,folder,'src',file));
            const id = crypto.createHash('sha256').update(data).digest('hex');
            const copy = path.join(out,folder,id,file);
            fs.mkdirSync(path.dirname(copy),{recursive:true});
            if (!fs.existsSync(copy)) fs.writeFileSync(copy,data,{flag:'wx'});
            assert.deepEqual(fs.readFileSync(copy),data);
            return vscode.workspace.openTextDocument(vscode.Uri.file(copy));
        }
        async function check(doc,fragment,word,header,line) {
            const text = doc.getText();
            const offset = text.indexOf(fragment);
            assert.ok(offset>=0 && fragment.includes(word),fragment);
            const pos = doc.positionAt(offset+fragment.indexOf(word)+1);
            const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,pos);
            const targets = hits.map(hit=>{
                const file = (hit.uri||hit.targetUri).fsPath;
                const at = (hit.range||hit.targetSelectionRange).start;
                const row = fs.readFileSync(file,'utf8').split(/\r?\n/)[at.line];
                return [path.basename(file),at.line+1,row.slice(at.character,at.character+word.length)];
            });
            report.checks.push({file:doc.fileName,fragment,word,targets});
            assert.deepEqual(targets,[[header,line,word]],fragment);
            if (header==='workbench.cppm') {
                const file = (hits[0].uri||hits[0].targetUri).fsPath;
                assert.equal(path.dirname(file),path.dirname(doc.fileName));
            }
        }
        // Open only main.cpp first. The interface must be discovered from
        // disk even when another target exports the same module and alias.
        async function workbench(number) {
            const folder = fs.readdirSync(source).find(name=>name.startsWith('lesson'+number+'_'));
            const src = path.join(source,folder,'src');
            const files = fs.readdirSync(src).filter(f=>/\.(cpp|cppm)$/.test(f)).sort();
            const hash = crypto.createHash('sha256');
            const inputs = files.map(name=>{
                const data = fs.readFileSync(path.join(src,name));
                hash.update(name).update(data);
                return [name,data];
            });
            const dest = path.join(out,'workspace',folder,hash.digest('hex'),'src');
            fs.mkdirSync(dest,{recursive:true});
            for (const [name,data] of inputs) {
                const file = path.join(dest,name);
                if (!fs.existsSync(file)) fs.writeFileSync(file,data,{flag:'wx'});
                assert.deepEqual(fs.readFileSync(file),data);
            }
            return vscode.workspace.openTextDocument(vscode.Uri.file(path.join(dest,'main.cpp')));
        }
        const connected = await workbench('47');
        const editor = await vscode.window.showTextDocument(connected,{preview:false});
        await check(connected,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',33);
        await check(connected,'import workbench','workbench','workbench.cppm',1);
        await check(connected,'app.show','show','engine.cppm',251);
        const pure = await workbench('46');
        assert.equal(vscode.workspace.getWorkspaceFolder(pure.uri)?.uri.fsPath,out);
        assert.equal(vscode.workspace.getWorkspaceFolder(connected.uri)?.uri.fsPath,out);
        await check(pure,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',20);
        await vscode.workspace.openTextDocument(vscode.Uri.joinPath(pure.uri,'..','workbench.cppm'));
        await check(connected,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',33);
        const pos = new vscode.Position(4,8);
        editor.selection = new vscode.Selection(pos,pos);
        await vscode.commands.executeCommand('kwon.cpp.goToDefinition');
        const target = path.join(path.dirname(connected.fileName),'workbench.cppm');
        for (let i=0;i<80 && vscode.window.activeTextEditor?.document.fileName!==target;i++)
            await new Promise(resolve=>setTimeout(resolve,50));
        const opened = vscode.window.activeTextEditor;
        assert.equal(opened.document.fileName,target);
        assert.equal(opened.selection.active.line,32);
        assert.equal(opened.selection.active.character,13);
        report.arrival = [target,33,14];
        await check(pure,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',20);
        await check(connected,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',33);
        const late = fs.mkdtempSync(path.join(out,'workspace','late-'));
        fs.copyFileSync(connected.fileName,path.join(late,'main.cpp'));
        const consumer = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(late,'main.cpp')));
        const absent = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',consumer.uri,pos);
        assert.deepEqual(absent,[],'A missing local module must not bind to another target');
        report.checks.push({file:consumer.fileName,word:'WorkbenchWindow',targets:[]});
        fs.copyFileSync(target,path.join(late,'workbench.cppm'));
        await check(consumer,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',33);
        fs.writeFileSync(path.join(late,'workbench.cppm'),'\n\n'+fs.readFileSync(target,'utf8'));
        await check(consumer,'WorkbenchWindow app','WorkbenchWindow','workbench.cppm',35);
        const empty = await open('00');
        await check(empty,'Mk::Window','Mk','engine.cppm',10);
        await check(empty,'Mk::Window','Window','engine.cppm',212);
        await check(empty,'app.show','show','engine.cppm',251);
        await check(empty,'engine()','engine','engine.cppm',34);
        await check(empty,'.run()','run','engine.cppm',82);
        await check(empty,'column(','column','builder.cppm',242);
        const labels = await open('01');
        await check(labels,'Mk::ui','ui','builder.cppm',9);
        await check(labels,'label(','label','builder.cppm',155);
        const count = await open('13');
        await check(count,'std::to_string','to_string','string',464);
        await check(count,'.onClick','onClick','controls_atoms.cppm',87);
        await check(count,'.text =','text','controls_atoms.cppm',18);
        // Exercise the new index against live edits without touching the lesson.
        const scratch = fs.mkdtempSync(path.join(out,'workspace','buffer-'));
        const scratchFile = path.join(scratch,'main.cpp');
        const original = count.getText();
        fs.writeFileSync(scratchFile,original);
        const editing = await vscode.workspace.openTextDocument(vscode.Uri.file(scratchFile));
        async function replaceBuffer(text) {
            const edit = new vscode.WorkspaceEdit();
            edit.replace(editing.uri,new vscode.Range(editing.positionAt(0),
                editing.positionAt(editing.getText().length)),text);
            assert.ok(await vscode.workspace.applyEdit(edit));
            assert.equal(editing.getText(),text);
        }
        const changed = original.replace('label("value"_id','button("fresh"_id')
            .replace('["value"_id].text','["fresh"_id].label');
        assert.notEqual(changed,original);
        try {
            await replaceBuffer(changed);
            await check(editing,'.label =','label','controls_atoms.cppm',86);
            await replaceBuffer(changed.replace('["fresh"_id]','["unknown"_id]'));
            const missing = editing.positionAt(editing.getText().indexOf('.label =')+2);
            const stale = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',editing.uri,missing);
            assert.deepEqual(stale,[],'Unresolved key must not reuse the last binding');
            report.checks.push({file:editing.fileName,word:'label',targets:[]});
        } finally {
            await replaceBuffer(original);
            await editing.save();
        }
        await check(editing,'.text =','text','controls_atoms.cppm',18);
        const resources = await open('24');
        await check(resources,'.resource<int>','resource','types.cppm',806);
        await check(resources,'std::to_string','to_string','string',464);
        const split = await workbench('43');
        const counterPanel = await vscode.workspace.openTextDocument(vscode.Uri.file(
            path.join(path.dirname(split.fileName),'counter_panel.cppm')));
        await check(counterPanel,'std::to_string','to_string','string',480);
        await check(counterPanel,'model.value','value','counter_model.cppm',5);
        const task = await vscode.workspace.openTextDocument(vscode.Uri.file(
            path.join(path.dirname(connected.fileName),'task_panel.cppm')));
        await check(task,'state.status','status','task_state.cppm',5);
        await check(task,'.enabled','enabled','controls_atoms.cppm',121);
        const jobSite = task.positionAt(task.getText().indexOf('job.start()')+5);
        const jobs = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',task.uri,jobSite);
        const declarations = jobs.map(hit=>{
            const file = (hit.uri||hit.targetUri).fsPath;
            assert.equal(path.dirname(file),path.dirname(task.fileName));
            const at = (hit.range||hit.targetSelectionRange).start;
            return [path.basename(file),at.line+1,at.character+1];
        }).sort();
        report.checks.push({file:task.fileName,word:'start',targets:declarations});
        assert.deepEqual(declarations,[['download_job.cppm',11,10],['inference_job.cppm',12,10],
                                      ['training_job.cppm',11,10]]);
        const model = await open('42');
        await check(model,'std::int64_t','int64_t','stdint.h',21);
        const train = await open('47','training_job.cppm');
        await check(train,'std::println','println','print',313);
        await check(train,'std::format','format','format',3076);
        await check(train,'std::clamp','clamp','algorithm',11941);
    } catch (error) {
        report.error = String(error.stack);
        throw error;
    } finally {
        fs.writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2));
        if (report.version) fs.writeFileSync(path.join(out,'report-'+report.version+'.json'),JSON.stringify(report,null,2));
    }
};
