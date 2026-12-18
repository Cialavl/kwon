'use strict';
// Run only in the isolated VS Code extension test host on the snapshot folder.
const vscode = require('vscode');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname,'../../build/mkvoc_type_probe');
const lessonPath = path.resolve(root,'../mkui_type_probe/main.cpp');
const emptyPath = path.resolve(root,'../mkui_type_probe/lesson00.cpp');
const report = path.join(root,'vscode/host_results.json');
const results = {};

function locate(doc,needle,delta=0) {
    const index = doc.getText().indexOf(needle);
    assert.ok(index>=0,needle);
    return doc.positionAt(index+delta);
}
async function query(doc,kind,needle,offset=0) {
    const command = 'vscode.execute'+kind+'Provider';
    const value = await vscode.commands.executeCommand(command,doc.uri,locate(doc,needle,offset));
    if (kind==='Hover') return value.flatMap(h=>h.contents.map(c=>c.value||c)).join('\n');
    if (kind==='CompletionItem') return value.items.map(c=>c.label);
    return value.map(l=>({file:path.basename((l.uri||l.targetUri).fsPath),
        line:(l.range||l.targetRange).start.line+1,column:(l.range||l.targetRange).start.character+1}));
}
async function change(doc,from,to) {
    const start = locate(doc,from);
    const edit = new vscode.WorkspaceEdit();
    edit.replace(doc.uri,new vscode.Range(start,doc.positionAt(doc.offsetAt(start)+from.length)),to);
    assert.ok(await vscode.workspace.applyEdit(edit));
    assert.ok(doc.isDirty);
}

async function tokens(doc,checks) {
    const command = 'vscode.provideDocumentSemanticTokens';
    const legend = await vscode.commands.executeCommand(command+'Legend',doc.uri);
    const response = await vscode.commands.executeCommand(command,doc.uri);
    assert.ok(legend && response,'semantic provider');
    const map = new Map(), data = response.data;
    let line=0, col=0, lastEnd=0;
    for (let i=0;i<data.length;i+=5) {
        line += data[i];
        col = (data[i] ? 0 : col)+data[i+1];
        const start = doc.offsetAt(new vscode.Position(line,col));
        assert.ok(start>=lastEnd && data[i+2]>0 && col+data[i+2]<=doc.lineAt(line).text.length);
        map.set(start,[legend.tokenTypes[data[i+3]],Boolean(data[i+4]&1),data[i+2]]);
        lastEnd = start+data[i+2];
    }
    const checked = {};
    for (const [needle,delta,type,decl=false,length] of checks) {
        const at = doc.offsetAt(locate(doc,needle,delta));
        const hit = map.get(at);
        if (!type) assert.equal(hit,undefined,needle);
        else {
            assert.deepEqual(hit,[type,decl,length || /^\w+/.exec(needle.slice(delta))[0].length],needle);
            checked[needle] = hit[0];
        }
    }
    return {count:map.size,checked};
}

async function lessonChecks() {
    // Use the ordinary workspace client, not the mkvoc-specific session.
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(lessonPath));
    const specs = [['Title','title','CaptionSpec',107],['Frames','frames','WidgetSpec',29],
        ['Panel','panel','BoxSpec',168]];
    results.lesson = {};
    results.lesson.chain = {};
    for (const [needle,offset,file,line] of [
        ['.margin(0)',2,'builder.cppm',196],
        ['.children(label',2,'builder.cppm',208],
        ['frames.root().name',15,'controls_display.cppm',121],
        ['frames.root().valueFn',15,'controls_display.cppm',123],
        ['win.mountLayout',5,'window.cppm',319],
        ['win.setLayout',5,'window.cppm',330],
        ['win.setContinuousRendering',5,'window.cppm',437],
        ['app.create<',5,'engine.cppm',82],
        ['app.run()',5,'engine.cppm',95]
    ]) {
        const defs = await query(doc,'Definition',needle,offset);
        results.lesson.chain[needle] = defs;
        assert.ok(defs.length===1 && defs[0].file===file && defs[0].line===line,needle);
    }
    results.lesson.calls = {};
    for (const [name,arg,line,column] of [
        ['label','title',128,6],['labelText','frames',63,47],
        ['column','panel',218,16],['label','hint',128,6]
    ]) {
        const needle = name+'("'+arg+'"_id';
        const defs = await query(doc,'Definition',needle,2);
        const hover = await query(doc,'Hover',needle,2);
        results.lesson.calls[arg] = {defs,hover};
        assert.deepEqual(defs,[{file:'builder.cppm',line,column}],needle);
        assert.ok(hover.includes('Mk::ui::'+name+'('),needle);
    }
    async function aliases(direct) {
        const group = results.lesson[direct?'direct':'twoStep'] = {};
        for (const [alias,factory,owner,line] of specs) {
            const text = (direct?'decltype('+factory+'())':alias+'Spec')+'::View';
            const at = text.length-3;
            const defs = await query(doc,'Definition',text,at);
            const hover = await query(doc,'Hover',text,at);
            group[alias] = {defs,hover};
            assert.ok(defs.some(d=>d.file==='builder.cppm' && d.line===line && d.column===8),text);
            assert.ok(hover.includes(owner+'::View'),text);
        }
    }
    await aliases(false);
    const src = doc.getText();
    const before = src.slice(src.indexOf('\t// 两段式'),src.indexOf('} // namespace LabelsUI'));
    assert.ok(before.includes('using PanelSpec'));
    const eol = doc.eol===vscode.EndOfLine.CRLF?'\r\n':'\n';
    await change(doc,before,specs.map(([alias,factory])=>
        '\tusing '+(alias+'View').padEnd(11)+'= decltype('+factory+'())::View;'+eol).join(''));
    assert.equal(locate(doc,'decltype(panel())::View').line+1,27);
    await aliases(true);
    results.lesson.tokens = await tokens(doc,[
        ['label("title"',0,'function'], ['.margin(0)',1,'method'],
        ['decltype(panel())::View',19,'type'], ['PanelView',0,'type',true],
        ['frames.root().name',14,'property'], ['"title"_id',1,null]
    ]);
    await change(doc,'win.setContinuousRendering(true);','panel["hint"_id].;');
    const hint = await query(doc,'Hover','panel["hint"_id].;',8);
    const labels = await query(doc,'CompletionItem','panel["hint"_id].;',17);
    results.lesson.hint = hint;
    results.lesson.textFn = labels.includes('textFn');
    assert.ok(hint.includes('Label<"hint",void>&') && results.lesson.textFn);
    await change(doc,'panel["hint"_id].;','panel["missing"_id];');
    const missing = await query(doc,'Hover','panel["missing"_id];',8);
    assert.ok(!missing.includes('Label<'));
    results.lesson.missingRejected = true;
    const selection = [
        'namespace SelectSample {',
        'struct Entry {int itemKey; int read() const noexcept {return itemKey;}};',
        'struct Other {int secondary;};',
        'template<class U> concept Keyed = requires(U x){x.itemKey;};',
        'template<class U> concept Readable = Keyed<U> && requires(U x){{x.read()} noexcept -> std::same_as<int>;};',
        'template<class U> struct Base {protected: int hidden; public: U get(int) const {return {};}};',
        'template<class U> struct Box {Other primary;};',
        'template<class U> struct Box<U*> : Base<U> {using Base<U>::get; Other get(double) const {return {};}};',
        'template<class U> auto pick(U x){return Other{};}',
        'template<Keyed U> auto pick(U x){return U{};}',
        'template<Readable U> auto pick(U x){return Box<U*>{};}',
        'auto selectedValue=pick(Entry{}).get(1).itemKey;',
        '}',
        'int main() {'
    ].join(eol);
    await change(doc,'int main() {',selection);
    results.lesson.specialization = await tokens(doc,[
        ['Readable U>',0,'interface'], ['Base<U>::get',5,'typeParameter'],
        ['pick(Entry{})',0,'function'], ['.get(1).itemKey',1,'method'],
        ['.get(1).itemKey',8,'property'], ['selectedValue',0,'variable',true]
    ]);
    const selected = await query(doc,'Definition','pick(Entry{})');
    assert.equal(selected.length,1);
    assert.equal(selected[0].line,locate(doc,'template<Readable U>').line+1);
    const inherited = await query(doc,'Definition','.get(1).itemKey',2);
    assert.equal(inherited.length,1);
    assert.equal(inherited[0].line,locate(doc,'U get(int)').line+1);
    assert.match(await query(doc,'Hover','selectedValue'),/\/\/ int/);
    await change(doc,'get(1).itemKey','get(1.5).itemKey');
    await tokens(doc,[['.get(1.5).itemKey',10,null]]);
    await change(doc,'get(1.5).itemKey','get(1.5).secondary');
    await tokens(doc,[['.get(1.5).secondary',10,'property']]);
    const extra = [
        'namespace DeepSample {',
        'struct Leaf {int innerMarker;};',
        'template<class T> struct Box {T item; T& get(){return item;}};',
        'using Layer0=Leaf;',
        ...Array.from({length:64},(_,i)=>'using Layer'+(i+1)+'=Box<Layer'+i+'>;'),
        'auto obj=Layer64{};',
        'auto result=obj'+'.get()'.repeat(64)+'.innerMarker;',
        'std::array<std::optional<Leaf>,4> entries;',
        'auto nested=entries[0].value().innerMarker;',
        '}',
        'int main() {'
    ].join(eol);
    await change(doc,'int main() {',extra);
    const line = locate(doc,'int innerMarker;').line+1;
    const deep = await query(doc,'Definition','.innerMarker;',2);
    const standard = await query(doc,'Definition','value().innerMarker',9);
    const hover = await query(doc,'Hover','auto result=obj',6);
    results.lesson.nested = {deep,standard,hover};
    assert.ok([deep,standard].every(items=>items.length===1 && items[0].file==='main.cpp'
        && items[0].line===line),'deep member definitions');
    assert.match(hover,/\/\/ int/);
    await change(doc,'value().innerMarker;','value().;');
    const items = await query(doc,'CompletionItem','value().;',8);
    assert.ok(items.includes('innerMarker'),'nested standard completion');
    results.lesson.nested.completion = true;
}

async function frontendChecks() {
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(emptyPath));
    const editor = await vscode.window.showTextDocument(doc);
    const show = await query(doc,'Definition','screen.show',8);
    assert.deepEqual(show,[{file:'engine.cppm',line:200,column:7}]);
    const local = await query(doc,'Definition','<EmptyScreen>',1);
    assert.equal(local[0].line,locate(doc,'struct EmptyScreen').line+1);
    const hover = await query(doc,'Hover','screen.show',1);
    assert.match(hover,/Mk::WindowHandle<EmptyScreen>/);
    assert.match(await query(doc,'Hover','app.create',5),/Mk::WindowHandle<EmptyScreen>/);
    assert.match(await query(doc,'Hover','screen.show',8),/\/\/ void/);
    const members = await query(doc,'CompletionItem','screen.show',7);
    assert.ok(members.includes('show') && members.includes('hide') && !members.includes('id_'));
    const marks = await tokens(doc,[['screen.show',7,'method'],['<EmptyScreen>',1,'struct']]);
    assert.equal(await vscode.commands.executeCommand('kwon.cpp.check'),0);
    editor.selection = new vscode.Selection(locate(doc,'screen.show'),locate(doc,'screen.show',6));
    const type = await vscode.commands.executeCommand('kwon.cpp.inspectType');
    assert.match(type,/Mk::WindowHandle<.*EmptyScreen>/);
    editor.selection = new vscode.Selection(locate(doc,'screen.show'),locate(doc,'screen.show',13));
    const result = await vscode.commands.executeCommand('kwon.cpp.inspectType');
    assert.equal(result,'void');
    assert.match(await query(doc,'Hover','screen.show',7),/decltype\(screen.show\(\)\) = void/);
    await change(doc,'screen.show();','screen.noSuchMethod();');
    assert.doesNotMatch(await query(doc,'Hover','screen.noSuchMethod',7),/MSVC/);
    assert.equal(await vscode.commands.executeCommand('kwon.cpp.check'),2);
    const issue = vscode.languages.getDiagnostics(doc.uri).find(d=>d.source==='Kwon MSVC' && d.code==='C2039');
    assert.ok(issue && issue.range.start.isEqual(locate(doc,'noSuchMethod')),'member diagnostic');
    await change(doc,'screen.noSuchMethod();','screen.show();');
    assert.ok(!vscode.languages.getDiagnostics(doc.uri).some(d=>d.source==='Kwon MSVC'));
    await change(doc,', 1280, 800);',');');
    assert.deepEqual(await query(doc,'Definition','screen.show',7),show);
    await change(doc,'<EmptyScreen>','<NotDeclared>');
    assert.deepEqual(await query(doc,'Definition','screen.show',7),[]);
    results.empty = {show,hover,members,marks,type,result,diagnostic:issue.code};
    await vscode.commands.executeCommand('workbench.action.files.revert');
}

async function entryChecks() {
    const open = name=>vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,'entry',name)));
    const main = await open('main.cpp');
    const voice = await open('voice_library.cpp');
    const refs = await query(main,'Reference','App app;',4);
    assert.deepEqual(refs.map(r=>r.line).sort(),[50,51],'app reference locations');
    assert.deepEqual((await query(main,'Reference','app.run',1)).map(r=>r.line).sort(),[50,51]);
    assert.match(await query(main,'Hover','app.run',1),/voc::ui::App/);
    const method = await query(main,'Definition','app.run',5);
    assert.equal(method[0].file,'application.ixx');
    assert.equal(method[0].line,13);
    const header = await query(main,'Definition','LocalFree(arguments)',1);
    assert.ok(header.some(h=>h.file.toLowerCase()==='winbase.h'));
    const imports = {};
    for (const [mod,file] of [['std','std.ixx'],['voc.audio.buffer.audio_clip','audio_clip.ixx'],
            ['voc.workflows.assets.voices.voice_library','voice_library.ixx'],
            ['voc.foundation.paths','fsutil.ixx'],['voc.foundation.text','text.ixx']]) {
        const defs = await query(voice,'Definition','import '+mod,6+mod.length);
        assert.equal(defs.length,1,mod);
        assert.equal(defs[0].file,file,mod);
        imports[mod]=defs[0];
    }
    const moduleRefs = await query(voice,'Reference','voc.foundation.paths',6);
    assert.ok(moduleRefs.some(r=>r.file==='voice_library.cpp' && r.line===5));
    const options = await query(voice,'CompletionItem','voc.foundation.paths',15);
    assert.ok(options.includes('voc.foundation.paths') && options.includes('voc.foundation.text'));
    const marks = await tokens(voice,[['voc.foundation.paths',15,'namespace']]);
    results.entry = {refs,method,header,imports,moduleRefs,marks};
    await change(main,'return app.run();','{ int app=0; ++app; } return app.run();');
    const outer = await query(main,'Reference','App app;',4);
    const inner = await query(main,'Reference','++app;',2);
    assert.equal(outer.length,2);
    assert.equal(inner.length,2);
    assert.ok(inner.every(x=>x.line===51 && !outer.some(y=>y.line===x.line && y.column===x.column)));
    await vscode.window.showTextDocument(main);
    await vscode.commands.executeCommand('workbench.action.files.revert');
}

exports.run = async function() {
    try {
        assert.equal(vscode.workspace.getConfiguration('files').get('autoSave'),'off');
        await vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc').activate();
        const open = name => vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,'src',name)));
        const layout = await open('main_layout.ixx');
        const cpp = await open('main_window.cpp');
        results.vscode = vscode.version;
        results.language = layout.languageId;
        results.extension = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc').packageJSON.version;
        assert.equal(layout.languageId,'cpp');
        await entryChecks();
        await frontendChecks();
        await lessonChecks();
        results.moduleTokens = await tokens(layout,[['::View;',2,'type'],['visit(help)',0,'parameter']]);
        results.view = await query(layout,'Definition','::View;',2);
        assert.ok(results.view.some(x=>x.file==='builder.cppm' && x.line===168));
        results.field = await query(cpp,'Definition','window.add',1);
        assert.ok(results.field.some(x=>x.file==='main_window.ixx' && x.line===23));
        results.reexport = await query(cpp,'Definition','main_ui::layout',10);
        assert.ok(results.reexport.some(x=>x.file==='main_layout.ixx' && x.line===79));
        results.param = await query(layout,'Definition','visit(help)',2);
        assert.ok(results.param.some(x=>x.line===72 && x.column===29));
        results.namespaceAlias = await query(cpp,'Definition','mk::setNextWindowSize',5);
        assert.ok(results.namespaceAlias.some(x=>x.file==='widget.cppm' && x.line===604));
        results.footer = await query(cpp,'Hover','footer["task"',9);
        assert.match(results.footer,/EllipsisLabel/);
        const identifier = 'latencyLive_7Q93';
        await change(layout,'label("totals"_id','label("'+identifier+'"_id, "Latency"), label("totals"_id');
        await change(cpp,'mk::setStretch(footer["task"_id], 1.f);','footer["'+identifier+'"_id].;');
        for (const kind of ['Label','Button']) {
            if (kind==='Button') await change(layout,'label("'+identifier,'button("'+identifier);
            const completion = await query(cpp,'CompletionItem','_id].;',5);
            const wanted = kind==='Label'?'textFn':'onClick';
            const unwanted = kind==='Label'?'onClick':'textFn';
            results[kind] = completion.filter(x=>['textFn','onClick','valueFn','textColor','enabled'].includes(x));
            assert.ok(completion.includes(wanted),kind+' missing '+wanted);
            assert.ok(!completion.includes(unwanted),kind+' stale '+unwanted);
            results[kind+'Type'] = await query(cpp,'Hover',identifier,1);
            assert.match(results[kind+'Type'],new RegExp('::'+kind+'<'));
        }
        await change(layout,'button("'+identifier+'"_id, "Latency")','button(');
        results.blocked = !(await query(cpp,'Hover',identifier,1)).includes(identifier);
        assert.ok(results.blocked);
        results.ok = true;
    } catch (e) {
        results.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(report,JSON.stringify(results,null,2));
        // Changes remain in memory only. Revert before the development host exits.
        for (const doc of vscode.workspace.textDocuments) {
            if (doc.isDirty && (doc.uri.fsPath===lessonPath || doc.uri.fsPath===emptyPath ||
                    doc.uri.fsPath===path.join(root,'entry','main.cpp') ||
                    doc.uri.fsPath.startsWith(path.join(root,'src')+path.sep))) {
                await vscode.window.showTextDocument(doc);
                await vscode.commands.executeCommand('workbench.action.files.revert');
            }
        }
    }
};
