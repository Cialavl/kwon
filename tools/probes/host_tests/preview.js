'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const out=path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const dir=path.join(out,'preview-sandbox');
const command=(id,...args)=>vscode.commands.executeCommand(id,...args);
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const active=()=>vscode.window.activeTextEditor;
const group=()=>vscode.window.tabGroups.activeTabGroup;
const tabs=()=>group().tabs.map(t=>path.basename(t.input.uri.fsPath));
const result={checks:[]};
const paths={main:'main.cpp',second:'second.cpp',other:'other.cpp',a:'vendor/a.cpp',b:'vendor/b.cpp',
    c:'docs/third_party/c.cpp',d:'external/d.cpp',e:'vendor/e.cpp',dirty:'vendor/dirty.cpp'};
const file=k=>path.resolve(dir,paths[k]);
const base=k=>path.basename(file(k));
const uri=k=>vscode.Uri.file(file(k));
const body='kwonTest_a\nkwonTest_b\nkwonTest_c\nkwonTest_d\nkwonTest_e\nkwonTest_second\nkwonTest_dirty\n';
const getTab=k=>group().tabs.find(t=>t.input.uri.fsPath===file(k));
async function open(k,preview=false) {
    await vscode.window.showTextDocument(uri(k),{preview});
    await wait(180);
}
function snapshot(label) {
    result.checks.push({label,tabs:tabs(),preview:group().tabs.filter(t=>t.isPreview).map(t=>t.label),
        active:path.basename(active().document.fileName)});
}
async function jump(k,preview) {
    const line=body.split('\n').indexOf('kwonTest_'+k);
    const pos=new vscode.Position(line,2);
    active().selection=new vscode.Selection(pos,pos);
    await command('kwon.cpp.goToDefinition');
    await wait(200);
    snapshot('jump '+k);
    assert.equal(active().document.fileName,file(k));
    assert.equal(group().activeTab.isPreview,preview);
    assert.equal(active().selection.active.line,0);
    if (preview) assert.equal(tabs().at(-1),base(k));
}
async function type(k,allowed) {
    const editor=active(), doc=editor.document;
    assert.equal(doc.uri.fsPath,file(k));
    assert.ok(doc.uri.fsPath.startsWith(dir+path.sep));
    const before=doc.getText();
    await command('type',{text:'X'});
    await wait(120);
    const changed=doc.getText()!==before;
    snapshot('type '+k+' '+changed);
    assert.equal(changed,allowed,'editor input at '+k);
    if (changed) {
        await command('undo');
        await wait(140);
        assert.equal(doc.getText(),before);
    }
}
exports.run=async function() {
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    await ext.activate();
    result.version=ext.packageJSON.version;
    for (const k of Object.keys(paths)) {
        fs.mkdirSync(path.dirname(file(k)),{recursive:true});
        fs.writeFileSync(file(k),body);
    }
    const provider=vscode.languages.registerDefinitionProvider({scheme:'file',language:'cpp'},{
        provideDefinition(doc,pos) {
            if (!doc.uri.fsPath.startsWith(dir+path.sep)) return;
            const k=doc.lineAt(pos.line).text.split('_')[1];
            if (Object.hasOwn(paths,k)) return new vscode.Location(uri(k),new vscode.Position(0,1));
        }
    });
    try {
        await open('main');
        await type('main',true);
        await open('other',true);
        await jump('a',true);
        assert.equal(getTab('other')?.isPreview,false,'preserve a project preview');
        await type('a',false);
        await jump('b',true);
        assert.equal(getTab('a'),undefined);
        await type('b',false);
        await command('workbench.action.navigateBack');
        await wait(450);
        snapshot('back');
        assert.equal(active().document.fileName,file('a'));
        await type('a',false);
        await command('workbench.action.navigateForward');
        await wait(450);
        snapshot('forward');
        assert.equal(active().document.fileName,file('b'));
        await command('workbench.action.keepEditor');
        await wait(180);
        assert.equal(getTab('b').isPreview,false);
        await type('b',false);
        await jump('c',true);
        assert.equal(getTab('b').isPreview,false);
        await command('kwon.cpp.allowExternalEdits');
        await wait(200);
        assert.equal(getTab('c').isPreview,false);
        await type('c',true);
        await jump('d',true);
        await jump('second',false);
        assert.equal(getTab('d')?.isPreview,true);
        await type('second',true);
        await jump('b',false);
        assert.equal(tabs().filter(t=>t===base('b')).length,1);
        await type('b',false);
        await jump('e',true);
        assert.equal(getTab('d'),undefined);
        await jump('c',false);
        await type('c',true);
        await open('dirty');
        assert.equal(active().document.fileName,file('dirty'));
        await command('type',{text:'X'});
        await wait(150);
        assert.ok(active().document.isDirty);
        const edited=active().document.getText();
        await open('main');
        await jump('dirty',false);
        assert.equal(active().document.getText(),edited);
        assert.ok(active().document.isDirty);
        await command('undo');
        await wait(150);
        assert.equal(active().document.getText(),body);
        snapshot('existing unsaved document preserved');
        for (const k of Object.keys(paths)) assert.equal(fs.readFileSync(file(k),'utf8'),body);
    } catch(e) {
        result.error=String(e.stack);
        throw e;
    } finally {
        provider.dispose();
        fs.writeFileSync(path.join(out,'preview.json'),JSON.stringify(result,null,2));
    }
};
