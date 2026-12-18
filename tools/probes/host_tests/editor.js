'use strict';
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../../mkvoc/code');
const out = path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const results = {vscode:vscode.version,checks:[],documents:[]};
const command = (name,...args)=>vscode.commands.executeCommand('vscode.'+name,...args);
const open = rel=>vscode.workspace.openTextDocument(vscode.Uri.file(path.resolve(root,rel)));

async function inspect(doc) {
    assert.equal(doc.languageId,'cpp');
    const [symbols,legend,response] = await Promise.all([
        command('executeDocumentSymbolProvider',doc.uri),
        command('provideDocumentSemanticTokensLegend',doc.uri),
        command('provideDocumentSemanticTokens',doc.uri)]);
    assert.ok(response && symbols?.length,'providers for '+doc.fileName);
    const table = new Map(),tokens = new Map();
    function visit(rows,prefix,parent) {
        for (const item of rows) {
            assert.ok(item.range.contains(item.selectionRange),item.name);
            if (parent) assert.ok(parent.range.contains(item.range),item.name);
            const key = prefix+item.name;
            if (!table.has(key)) table.set(key,[]);
            table.get(key).push(item);
            visit(item.children||[],key+'/',item);
        }
    }
    visit(symbols,'',null);
    let line=0,col=0;
    const d=response.data;
    for (let i=0;i<d.length;i+=5) {
        line+=d[i];
        col=(d[i]?0:col)+d[i+1];
        const flags=legend.tokenModifiers.filter((v,k)=>d[i+4]&(1<<k));
        tokens.set(doc.offsetAt(new vscode.Position(line,col)),[legend.tokenTypes[d[i+3]],flags]);
    }
    results.documents.push({name:path.basename(doc.fileName),symbols:table.size,tokens:tokens.size,version:doc.version});
    return {
        table,
        symbol(key,kind,selection,n=1) {
            const rows=table.get(key)||[];
            assert.equal(rows.length,n,key+' among '+[...table.keys()].slice(0,15));
            for (const row of rows) {
                assert.equal(row.kind,vscode.SymbolKind[kind],key+' kind '+vscode.SymbolKind[row.kind]);
                assert.equal(doc.getText(row.selectionRange),selection,key);
            }
            results.checks.push([key,kind,n]);
            return rows[0];
        },
        token(needle,part,kind,...flags) {
            const loc=doc.getText().indexOf(needle);
            assert.ok(loc>=0 && needle.includes(part),needle);
            const found=tokens.get(loc+needle.lastIndexOf(part));
            assert.equal(found?.[0],kind,needle+' '+JSON.stringify(found));
            for (const flag of flags) assert.ok(found[1].includes(flag),needle+' '+flag);
            results.checks.push([needle,kind,...flags]);
        }
    };
}

exports.run=async function() {
    try {
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        results.version=ext.packageJSON.version;
        const lesson=await inspect(await open('../../mkui_learn/samples/lesson01_labels/llvm/main.cpp'));
        lesson.token('explicit LabelsScreen','LabelsScreen','method','classConstructor');
        lesson.token('Mk::window','Mk','namespace');
        lesson.token('using namespace Mk::ui','ui','namespace');
        lesson.token('win.mountLayout','win','parameter');
        lesson.token('win.mountLayout','mountLayout','method');
        lesson.token('frames(win.mountLayout','frames','property');
        lesson.token('ColumnLayout{.spacing','spacing','property');
        lesson.token('{.fixedH','fixedH','property');
        lesson.token('setSizeOverrides(title.root','setSizeOverrides','function');
        lesson.token('title.root','root','method');
        lesson.token('frames.root().valueFn','valueFn','property');
        lesson.token('std::to_string','to_string','function');
        const palette=vscode.workspace.getConfiguration('editor').get('semanticTokenColorCustomizations');
        const rules=palette?.['[Visual Studio 2017 Dark - C++]']?.rules;
        results.rules=rules;
        const colors=['namespace','type','method','function','property','variable','parameter'].map(t=>rules?.[t+':cpp']);
        assert.ok(colors.every(c=>/^#[0-9a-f]{6}$/i.test(c)),JSON.stringify(palette));
        assert.equal(new Set(colors).size,colors.length);
        results.checks.push(['C++ theme',...colors]);
        const main=await inspect(await open('app/gui/windows/main_window.ixx'));
        main.symbol('voc/ui/MainWindow','Class','MainWindow');
        main.symbol('voc/ui/MainWindow/MainWindow','Constructor','MainWindow');
        main.symbol('voc/ui/MainWindow/onMessage','Method','onMessage',2);
        main.symbol('voc/ui/MainWindow/host_','Field','host_');
        main.token('host_;','host_','property','declaration');
        const actions=await inspect(await open('app/gui/windows/commands.cpp'));
        actions.symbol('voc/ui/MainWindow::bind_actions','Method','bind_actions');
        actions.token('::bind_actions','bind_actions','method','declaration','definition');
        actions.token('DesktopApp& owner','owner','parameter','declaration');
        actions.token('auto* app','app','variable','local');
        actions.token('app->page','page','property');
        actions.token('screen::Studio','Studio','enumMember');
        actions.token('app->cancel_run','cancel_run','method');
        const state=await inspect(await open('app/gui/desktop_state.ixx'));
        state.symbol('voc/screen/PageId/Studio','EnumMember','Studio');
        state.symbol('voc/DesktopApp/page','Field','page');
        state.token('Studio, Library','Studio','enumMember','readonly');
        const app=await inspect(await open('app/gui/application.ixx'));
        app.token('DesktopApp state_', 'DesktopApp','struct');
        app.symbol('voc/ui/App/run','Method','run');
        const cli=await inspect(await open('app/cli/commands/annotation.cpp'));
        cli.token('std::size_t','size_t','type');
        cli.token('std::vector','vector','class');
        const ctorDoc=await open('backend/inference/backends/ctranslate2/model.cpp');
        const ctor=await inspect(ctorDoc);
        ctor.token('folder(std::move','folder','property');
        ctor.token('move(folder)','folder','parameter');
        for (const [needle,offset,line] of [['folder(std::move',0,29],['move(folder)',5,15]]) {
            const pos=ctorDoc.positionAt(ctorDoc.getText().indexOf(needle)+offset);
            const [hit]=await command('executeDefinitionProvider',ctorDoc.uri,pos);
            assert.equal((hit.range||hit.targetRange).start.line+1,line);
            results.checks.push([needle,'definition',line]);
        }
        // Unsaved file in the isolated profile. Never edit any project file.
        const sample=path.join(out,'reflection.cpp');
        const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(sample));
        const probe=await inspect(doc);
        const field=probe.symbol('ALightBeacon/Mode','Field','Mode');
        assert.ok(doc.getText(field.range).startsWith('UPROPERTY('));
        probe.symbol('ALightBeacon/SetMode','Method','SetMode');
        probe.symbol('ELightMode/Pulse','EnumMember','Pulse');
        probe.token('UPROPERTY(','UPROPERTY','macro');
        probe.token('ELightMode Mode','Mode','property');
        probe.token('SetMode(ELightMode','SetMode','method');
        probe.token('MaxCount = 2','MaxCount','property','static','readonly');
        probe.token('/* 😀 */ int Value','Value','property');
        probe.token('DECLARE_PAIR(T, N)','N','parameter','declaration');
        probe.token('pair<T, T> N','N','parameter');
        probe.symbol('demo/Box','Struct','Box');
        probe.symbol('demo/Box/~Box','Method','Box');
        probe.symbol('demo/Box<T>::set','Method','set');
        probe.token('Box<T>::set','Box','struct');
        probe.token('template<class T>', 'T','typeParameter','declaration');
        probe.token('// int Skip','Skip',undefined);
        assert.ok(![...probe.table.keys()].some(n=>/GENERATED_BODY|UPROPERTY|Skip/.test(n)));
        const edit=new vscode.WorkspaceEdit();
        edit.replace(doc.uri,field.selectionRange,'CurrentMode');
        assert.ok(await vscode.workspace.applyEdit(edit));
        const updated=await inspect(doc);
        updated.symbol('ALightBeacon/CurrentMode','Field','CurrentMode');
        updated.token('ELightMode CurrentMode','CurrentMode','property');
        assert.ok(!updated.table.has('ALightBeacon/Mode'));
        assert.ok(doc.isDirty);
    } catch (e) {
        results.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(out,'host.json'),JSON.stringify(results,null,2));
    }
};
