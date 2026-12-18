'use strict';
const vscode = require('vscode');
const path = require('node:path');

const dependency = /(?:^|[\\/])(?:third[_-]?party|external|vendor|vcpkg_installed|_deps|node_modules)(?:[\\/]|$)/i;
const msvcHeader = /[\\/]VC[\\/]Tools[\\/]MSVC[\\/][\d.]+[\\/]include[\\/][\w.\\/]+$/i;
const execute = (id,...args)=>vscode.commands.executeCommand(id,...args);
const tabUri = tab=>tab?.input instanceof vscode.TabInputText ? tab.input.uri : undefined;
const key = uri=>uri?.toString();
function contains(root,file) {
    const rel=path.relative(root,file);
    return !path.isAbsolute(rel) && rel!=='..' && !rel.startsWith('..'+path.sep);
}
function project(roots,uri) {
    return roots.some(root=>contains(root,uri.fsPath) && !dependency.test(path.relative(root,uri.fsPath)));
}

// Moving an existing preview pins it. The public showTextDocument API omits the
// tab index, so use VS Code's open command with an insertion index when available.
// Never close a tab ourselves: native preview replacement protects dirty files.
async function previewAtEnd(group,uri,pos) {
    const selection={startLineNumber:pos.line+1,startColumn:pos.character+1,
        endLineNumber:pos.line+1,endColumn:pos.character+1};
    try {
        await execute('_workbench.open',uri,[group.viewColumn-1,{
            pinned:false,index:group.tabs.length,selection,selectionSource:'code.navigation'
        }]);
    } catch (err) {
        if (!/command.*not found/i.test(String(err))) throw err;
        await vscode.window.showTextDocument(uri,{viewColumn:group.viewColumn,preview:true,
            selection:new vscode.Range(pos,pos)});
    }
}

function arrangeTabs(context,localRoots,query,log=()=>{}) {
    const groups=vscode.window.tabGroups;
    const external=new Map();
    const opened=new WeakSet();
    const cppModes=new WeakMap();
    let pending, timer, sequence=0, unlockVisible=false;

    function rootsFor(uri) {
        const prior=external.get(key(uri));
        if (prior) return prior.roots;
        const workspace=(vscode.workspace.workspaceFolders||[])
            .filter(f=>f.uri.scheme==='file').map(f=>f.uri.fsPath);
        const roots=workspace.concat(localRoots.filter(root=>contains(root,uri.fsPath)));
        return roots.some(root=>contains(root,uri.fsPath)) ? roots : [...roots,path.dirname(uri.fsPath)];
    }
    function remember(uri,roots) {
        const id=key(uri);
        if (!external.has(id)) external.set(id,{roots});
        return external.get(id);
    }
    function expect(doc,hits) {
        const editor=vscode.window.activeTextEditor;
        if (!editor || editor.document!==doc || !hits?.length) return hits;
        const targets=hits.filter(loc=>loc.uri.scheme==='file' && key(loc.uri)!==key(doc.uri));
        pending=targets.length ? {group:groups.activeTabGroup,roots:rootsFor(doc.uri),
            targets,until:Date.now()+(targets.length>1?12000:3500)} : undefined;
        return hits;
    }

    // Session overrides belong to the resource, so keeping or double-clicking
    // its preview never has to reapply the lock. Leave existing dirty buffers alone.
    function syncLock() {
        const editor=vscode.window.activeTextEditor;
        const state=external.get(key(editor?.document.uri));
        if (state && !state.lock && !state.editable && !editor.document.isDirty) {
            state.lock=execute('workbench.action.files.setActiveEditorReadonlyInSession')
                .catch(err=>{
                    state.lock=undefined;
                    vscode.window.showWarningMessage('Kwon 无法启用外部源码只读模式。'+String(err));
                });
        }
        const visible=!!state?.lock;
        if (unlockVisible!==visible) {
            unlockVisible=visible;
            void execute('setContext','kwon.externalReadonly',visible);
        }
        const doc=editor?.document;
        // A directly opened extensionless SDK file has no preview state.
        // Language detection is independent of read-only and tab ownership.
        if (doc?.uri.scheme==='file' && msvcHeader.test(doc.uri.fsPath) && !doc.isClosed &&
            (state || !path.extname(doc.uri.fsPath)) &&
            ['plaintext','c'].includes(doc.languageId)) {
            if (!cppModes.has(doc)) cppModes.set(doc,vscode.languages.setTextDocumentLanguage(doc,'cpp')
                .catch(err=>console.warn('Kwon MSVC header language',err)));
            return Promise.all([state?.lock,cppModes.get(doc)]);
        }
        return state?.lock;
    }
    async function allowEditing() {
        const editor=vscode.window.activeTextEditor;
        const state=external.get(key(editor?.document.uri));
        if (!state?.lock) return;
        await state.lock;
        if (editor!==vscode.window.activeTextEditor || !state.lock) return;
        await execute('workbench.action.keepEditor',editor.document.uri);
        if (editor!==vscode.window.activeTextEditor) return;
        // Remove our session override. Respect any independent user/OS restriction.
        await execute('workbench.action.files.resetActiveEditorReadonlyInSession');
        state.lock=undefined;
        state.editable=true;
        syncLock();
    }

    async function goToDefinition() {
        const editor=vscode.window.activeTextEditor;
        if (!editor) return;
        const doc=editor.document, pos=editor.selection.active, version=doc.version;
        const group=groups.activeTabGroup, request=++sequence;
        const current=()=>request===sequence && editor===vscode.window.activeTextEditor &&
            editor.selection.active.isEqual(pos) && doc.version===version && group===groups.activeTabGroup;
        log('转到定义 '+path.basename(doc.fileName)+' '+(pos.line+1)+':'+(pos.character+1));
        let hits;
        try {
            hits=await execute('vscode.executeDefinitionProvider',doc.uri,pos);
            log('VS Code 定义提供器返回 '+(hits?.length||0)+' 个位置');
        } catch (err) {
            log('VS Code 定义提供器失败 '+String(err));
        }
        if (!current()) return;
        // The command API can return no locations when the editor context key
        // has not observed our provider yet. Query the same project service
        // directly as a fallback; this is the provider's own implementation.
        if (!hits?.length && query) {
            const cancel=new vscode.CancellationTokenSource();
            try {
                const rows=await query('definition',doc,pos,cancel.token);
                if (!current()) return;
                hits=(rows||[]).map(hit=>new vscode.Location(vscode.Uri.file(hit.path),
                    new vscode.Range(hit.range.start.line,hit.range.start.character,
                        hit.range.end.line,hit.range.end.character)));
                log('直接定义查询返回 '+hits.length+' 个位置');
            } catch (err) {
                log('直接定义查询失败 '+String(err));
                hits=[];
            } finally { cancel.dispose(); }
        }
        if (!current()) return;
        const hit=hits?.length===1 ? hits[0] : undefined;
        const uri=hit?.uri || hit?.targetUri;
        const range=hit?.range || hit?.targetSelectionRange || hit?.targetRange;
        // Preserve native peek, ambiguity handling, and same-document jumps.
        if (!range || uri?.scheme!=='file')
            return execute('editor.action.revealDefinition');
        if (key(uri)===key(doc.uri)) {
            editor.selection=new vscode.Selection(range.start,range.start);
            editor.revealRange(range,vscode.TextEditorRevealType.InCenter);
            return;
        }
        pending=undefined;
        const roots=rootsFor(doc.uri), local=project(roots,uri);
        const existing=[group,...groups.all.filter(g=>g!==group)]
            .flatMap(g=>g.tabs).find(t=>key(tabUri(t))===key(uri));
        if (!local) remember(uri,roots);
        if (existing || local) {
            // Reuse an open document where it lives. Never demote a kept tab.
            await vscode.window.showTextDocument(uri,{viewColumn:existing?.group.viewColumn??group.viewColumn,
                preview:!local && existing?.isPreview,selection:new vscode.Range(range.start,range.start)});
        } else {
            // VS Code offers one preview slot per editor group. Preserve a
            // project preview or another extension's preview before reusing it.
            const other=group.tabs.find(t=>t.isPreview);
            if (other && !external.has(key(tabUri(other)))) {
                const previous=tabUri(other);
                if (!previous) return execute('editor.action.revealDefinition');
                await execute('workbench.action.keepEditor',previous);
                if (!current()) return;
                if (group.tabs.some(t=>t.isPreview && !external.has(key(tabUri(t)))))
                    return execute('editor.action.revealDefinition');
            }
            await previewAtEnd(group,uri,range.start);
        }
        if (key(vscode.window.activeTextEditor?.document.uri)===key(uri)) await syncLock();
    }

    async function place() {
        const group=groups.activeTabGroup, tab=group.activeTab, editor=vscode.window.activeTextEditor;
        const uri=tabUri(tab);
        if (!editor || uri?.scheme!=='file' || key(uri)!==key(editor.document.uri)) return;
        const tabs=group.tabs, index=tabs.indexOf(tab);
        if (index<0) return;
        const arrived=pending && Date.now()<pending.until && pending.group===group &&
            pending.targets.some(loc=>key(loc.uri)===key(uri) && loc.range.contains(editor.selection.active));
        if (arrived) {
            const {roots}=pending;
            pending=undefined;
            if (!project(roots,uri)) {
                remember(uri,roots);
                syncLock();
                if (opened.has(tab) && !tab.isPinned && !tab.isPreview && index!==tabs.length-1)
                    await execute('moveActiveEditor',{by:'tab',to:'last'});
                opened.delete(tab);
                return;
            }
        }
        if (!opened.has(tab)) return;
        opened.delete(tab);
        if (tab.isPinned || tab.isPreview || external.has(key(uri))) return;
        // Only move the current newly opened project tab, never activate
        // another tab to sort it. Manual reordering and sticky tabs win.
        let first=index;
        while (first>0) {
            const prior=tabs[first-1], state=external.get(key(tabUri(prior)));
            if (!state || prior.isPinned || !project(state.roots,uri)) break;
            first--;
        }
        if (first!==index)
            await execute('moveActiveEditor',{by:'tab',to:'position',value:first+1});
    }
    function schedule() {
        clearTimeout(timer);
        timer=setTimeout(()=>place().catch(err=>console.warn('Kwon tab placement',err)),45);
    }
    context.subscriptions.push({dispose:()=>clearTimeout(timer)},
        vscode.commands.registerCommand('kwon.cpp.goToDefinition',goToDefinition),
        vscode.commands.registerCommand('kwon.cpp.allowExternalEdits',allowEditing),
        groups.onDidChangeTabs(event=>{
            for (const tab of event.opened) opened.add(tab);
            if (event.opened.length || pending) schedule();
        }),
        vscode.window.onDidChangeActiveTextEditor(()=>{syncLock();schedule();}),
        vscode.window.onDidChangeTextEditorSelection(event=>{
            if (pending && event.textEditor===vscode.window.activeTextEditor) {
                if (pending.until<Date.now()) pending=undefined;
                else schedule();
            }
        }));
    syncLock();
    return {expect};
}

module.exports={arrangeTabs};
