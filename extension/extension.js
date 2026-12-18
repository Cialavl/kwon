'use strict';
const vscode = require('vscode');
const path = require('node:path');

const root = process.env.KWON_ROOT || path.resolve(__dirname, '..');
const backend = path.join(root, 'tools/probes');
const snapshots = path.join(root, 'build/mkvoc_type_probe');
const selector = { language: 'cpp', scheme: 'file' };
let log;

// Native Outline navigates to selectionRange.start with a collapsed selection.
// The extension API reports this as a command, without a dedicated Outline event.
function outlineViewport(context) {
    const documents = new WeakMap();
    const targetLine = vscode.window.createTextEditorDecorationType({
        isWholeLine:true,
        backgroundColor:new vscode.ThemeColor('kwon.outlineTargetBackground'),
        borderColor:new vscode.ThemeColor('kwon.outlineTargetBorder'),
        borderStyle:'solid', borderWidth:'0 0 0 4px',
        rangeBehavior:vscode.DecorationRangeBehavior.ClosedClosed
    });
    let jump, timer, highlighted;
    function clearTarget() {
        clearTimeout(timer);
        if (highlighted && vscode.window.visibleTextEditors.includes(highlighted.editor))
            highlighted.editor.setDecorations(targetLine,[]);
        highlighted=undefined;
    }
    function remember(doc, symbols) {
        const positions = new Set();
        function visit(symbol) {
            positions.add(doc.offsetAt(symbol.selectionRange.start));
            symbol.children.forEach(visit);
        }
        symbols.forEach(visit);
        documents.set(doc, {version:doc.version, positions});
        return symbols;
    }
    function navigation(locations) {
        if (locations?.length) jump = {locations, until:Date.now()+1200};
        return locations;
    }
    context.subscriptions.push(targetLine,{dispose:()=>clearTimeout(timer)},
        vscode.window.onDidChangeActiveTextEditor(clearTarget),
        vscode.workspace.onDidChangeTextDocument(({document,contentChanges})=>{
            if (contentChanges.length && highlighted?.editor.document===document) clearTarget();
        }),
        vscode.window.onDidChangeTextEditorSelection(({textEditor:editor,selections,kind})=>{
            if (editor!==vscode.window.activeTextEditor) return;
            clearTarget();
            if (kind!==vscode.TextEditorSelectionChangeKind.Command ||
                selections.length!==1 || !selections[0].isEmpty) return;
            const doc=editor.document, entry=documents.get(doc), pos=selections[0].active;
            if (entry?.version!==doc.version || !entry.positions.has(doc.offsetAt(pos))) return;
            if (jump && jump.until>Date.now() && jump.locations.some(loc=>
                loc.uri.toString()===doc.uri.toString() && loc.range.start.isEqual(pos))) return;
            // Keep the landing line visible even when Outline retains focus.
            // A decoration preserves semantic colors and doesn't select text.
            const line=doc.lineAt(pos.line).range;
            editor.setDecorations(targetLine,[line]);
            highlighted={editor,line};
            const ranges=editor.visibleRanges;
            if (!ranges.length) return;
            const top=ranges[0].start.line, bottom=ranges[ranges.length-1].end.line;
            if (pos.line<top || pos.line>bottom || Math.min(pos.line-top,bottom-pos.line)>2) return;
            // Let the workbench finish its own reveal first. Never move the caret.
            timer=setTimeout(()=>{
                if (editor===vscode.window.activeTextEditor && doc.version===entry.version &&
                    editor.selection.isEmpty && editor.selection.active.isEqual(pos))
                    editor.revealRange(new vscode.Range(pos,pos),vscode.TextEditorRevealType.InCenter);
            },40);
        }));
    return {remember,navigation,get target() { return highlighted?.line; }};
}

function activate(context) {
    require('./background').register(context);
    log = vscode.window.createOutputChannel('Kwon C++');
    context.subscriptions.push(log);
    const query = require('./nativeNavigation').register(context, log, path.join(backend, 'source_roots.json'));
    if (vscode.workspace.textDocuments.some(doc => doc.languageId === 'cpp'))
        return activateCpp(context, query);
    let cpp;
    const listener = vscode.workspace.onDidOpenTextDocument(doc => {
        if (doc.languageId !== 'cpp') return;
        listener.dispose();
        cpp = activateCpp(context, query);
    });
    context.subscriptions.push(listener);
    if (context.extensionMode === vscode.ExtensionMode.Test)
        return { get outlineTarget() { return cpp?.outlineTarget; } };
}

function activateCpp(context, query) {
    const viewport = outlineViewport(context);
    const tabs = require('./navigationTabs').arrangeTabs(context, [snapshots], query, text => log.appendLine('[导航] ' + text));
    require('./nativeProviders').register(context, selector, query, viewport, tabs);
    if (context.extensionMode === vscode.ExtensionMode.Test)
        return { get outlineTarget() { return viewport.target; } };
}

function deactivate() {}
module.exports = { activate, deactivate };
