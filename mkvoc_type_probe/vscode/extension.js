'use strict';
const vscode = require('vscode');
const path = require('node:path');
const readline = require('node:readline');
const { spawn } = require('node:child_process');

// Only launch the local user's fixed toolchain. A workspace cannot select an executable.
const os = require('node:os');
const root = process.env.KWON_ROOT || path.join(os.homedir(), 'Desktop', 'kwon');
const backend = path.join(root, 'mkvoc_type_probe');
const python = 'C:/No_Install_Apps/python/.pixi/envs/default/python.exe';
const snapshots = path.join(root, 'build/mkvoc_type_probe');
const selector = { language: 'cpp', scheme: 'file' };
let log;
const sessions = new Map();

function inside(dir, file) {
    const relative = path.relative(dir, file);
    return !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative) && relative !== '..';
}

function group(doc) {
    // Only the archived test inputs use the frozen module catalog. Live
    // projects need the folder's build selection and LocalModules refresh.
    if (inside(snapshots, doc.uri.fsPath)) return 'snapshot';
    return vscode.workspace.getWorkspaceFolder(doc.uri)?.uri.toString() || path.dirname(doc.uri.fsPath);
}

class Session {
    constructor(name) {
        this.name = name;
        this.pending = new Map();
        this.sent = new Map();
        this.closed = new Set();
        this.generation = 0;
        this.id = 0;
        this.child = spawn(python, ['-E', '-s', '-B', '-X', 'utf8', path.join(backend, 'semantic_server.py'),
            name === 'snapshot' ? name : ''], {
            cwd: backend, windowsHide: true, stdio: ['pipe','pipe','pipe']
        });
        const lines = readline.createInterface({input:this.child.stdout, crlfDelay:Infinity});
        lines.on('line', line => {
            try {
                const msg = JSON.parse(line);
                const item = this.pending.get(msg.id);
                if (!item) return;
                this.pending.delete(msg.id);
                this.watchProgress();
                if (msg.error) {
                    log.appendLine(msg.error);
                    this.sent.clear();
                }
                item.finish(msg.value);
            } catch (e) {
                log.appendLine(String(e));
                this.dispose();
            }
        });
        this.child.stderr.on('data', buf => log.append(buf.toString('utf8')));
        this.child.stdin.on('error', e => { log.appendLine(String(e)); this.dispose(); });
        this.child.on('error', e => { log.appendLine(String(e)); this.dispose(); });
        this.child.on('exit', () => this.dispose());
    }

    // Manual commands may take time to inspect transitive includes.
    watchProgress() {
        clearTimeout(this.watchdog);
        this.watchdog = undefined;
        if (this.pending.size && !this.stopped) {
            this.watchdog = setTimeout(() => {
                log.appendLine('No response from the analysis worker for 120 seconds. Restarting on next request.');
                this.dispose();
            },120000);
        }
    }

    request(op, doc, pos, token, options) {
        if (token.isCancellationRequested || this.stopped) return;
        const files = [];
        for (const d of vscode.workspace.textDocuments) {
            if (!vscode.languages.match(selector,d) || group(d)!==this.name) continue;
            const file = d.uri.fsPath;
            if (this.sent.get(file)===d.version) continue;
            files.push({path:file,text:d.getText(),version:d.version});
            this.sent.set(file,d.version);
        }
        const generation = this.generation;
        const prefs = vscode.workspace.getConfiguration('kwon.cpp',doc.uri);
        const workspace = Object.fromEntries(['buildDirectory','configuration','target'].map(
            key=>[key,prefs.get(key,'')]));
        workspace.root = vscode.workspace.getWorkspaceFolder(doc.uri)?.uri.fsPath || '';
        const request = {...options,workspace,id:++this.id,op,path:doc.uri.fsPath,version:doc.version,
            line:pos.line,character:pos.character,files,closed:[...this.closed]};
        this.closed.clear();
        return new Promise(resolve => {
            const item = {finish: value => {
                resolve(!token.isCancellationRequested && !doc.isClosed &&
                    generation===this.generation &&
                    request.version===doc.version ? value : undefined);
            }};
            this.pending.set(request.id,item);
            if (this.pending.size===1) this.watchProgress();
            this.child.stdin.write(JSON.stringify(request)+'\n');
        });
    }

    changed(doc,closed) {
        this.generation++;
        if (closed) {
            this.sent.delete(doc.uri.fsPath);
            this.closed.add(doc.uri.fsPath);
        }
    }

    dispose() {
        if (this.stopped) return;
        this.stopped = true;
        clearTimeout(this.watchdog);
        for (const item of this.pending.values()) item.finish(undefined);
        this.pending.clear();
        if (sessions.get(this.name)===this) sessions.delete(this.name);
        this.child.stdin.end();
        // Let the server release the child parser on EOF before forced termination.
        const child = this.child;
        const timer = setTimeout(() => { if (child.exitCode===null) child.kill(); },1500);
        timer.unref();
    }
}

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

// This entry point is only used by explicit grammar and build commands.
async function inspect(op,doc,pos,token,options) {
    if (!vscode.workspace.isTrusted || token.isCancellationRequested) return;
    const name = group(doc);
    if (!sessions.has(name)) sessions.set(name,new Session(name));
    const session=sessions.get(name);
    try { return await session.request(op,doc,pos,token,options); }
    finally { if (!session.pending.size) session.dispose(); }
}

async function inspectActivity() {
    const editor = vscode.window.activeTextEditor;
    if (!editor || !vscode.languages.match(selector,editor.document)) return;
    const doc = editor.document;
    const pos = editor.selection.active;
    const cancel = new vscode.CancellationTokenSource();
    try {
        const data = await inspect('buildActivity',doc,pos,cancel.token);
        if (!data || editor !== vscode.window.activeTextEditor || !editor.selection.active.isEqual(pos)) return;
        const states = {
            active:'当前分支生效',
            inactive:'当前分支已被预处理排除',
            control:'条件编译指令',
            varies:data.visits > 1 ? '仅在部分包含中生效' : '仅在部分目标中生效',
            unobserved:'本次完整构建记录中没有此文件',
            unknown:'缺少可确认的编译上下文。请检查构建目录，或从包含它的源文件跳转。'
        };
        const parts = [path.basename(doc.fileName) + ' 第 ' + (pos.line+1) + ' 行', states[data.status]];
        if (data.source && data.source.toLowerCase() !== doc.fileName.toLowerCase()) {
            const label = data.representative ? '从 ' + data.includingUnits + ' 个入口中选用 ' : '编译入口 ';
            parts.push(label + vscode.workspace.asRelativePath(data.source));
        }
        if (data.target) parts.push('构建目标 ' + data.target);
        if (data.visits > 1) parts.push('该入口包含此文件 ' + data.visits + ' 次');
        if (data.targets?.length && data.status!=='control')
            parts.push('生效目标 ' + data.targets.join('、'));
        const message = parts.join(' · ');
        log.appendLine(message);
        vscode.window.showInformationMessage(message);
        return data;
    } finally {
        cancel.dispose();
    }
}

async function inspectGrammar(mode) {
    const editor = vscode.window.activeTextEditor;
    if (!editor || !vscode.languages.match(selector,editor.document)) return;
    const {document:doc,selection} = editor;
    const version = doc.version;
    const cancel = new vscode.CancellationTokenSource();
    try {
        const entries = await inspect('grammarEntries',doc,selection.start,cancel.token);
        if (!entries) return;
        if (entries.grammarError) return vscode.window.showErrorMessage(entries.grammarError);
        const first = selection.isEmpty ? ['translation-unit','preprocessing-file'] :
            ['expression','declaration','statement','type-id','template-declaration','requires-expression'];
        const rank = item => first.includes(item.label) ? first.indexOf(item.label) : first.length;
        entries.sort((a,b)=>rank(a)-rank(b));
        entries.unshift({label:'编辑器 AST',description:'当前语法树，选区显示最小包围节点',editorAst:true},
            {label:'宏展开后的文法树',description:'在当前文件中展开宏，显示调用处与参数位置',expand:true});
        const pick = mode==='editorAst' ? entries[0] : await vscode.window.showQuickPick(entries,{
            title:'C++23 N4950 · '+(selection.isEmpty?'当前文件':'选中范围'),
            placeHolder:'选择文法入口，含预处理指令的原文可选 preprocessing-file'
        });
        if (!pick || doc.isClosed || doc.version!==version) return;
        const point = ({line,character}) => ({line,character});
        const range = selection.isEmpty ? undefined : {start:point(selection.start),end:point(selection.end)};
        const result = await inspect(pick.editorAst?'editorAst':pick.expand?'expandedAst':'grammar',doc,selection.start,cancel.token,
            {production:pick.label,range});
        if (!result) return;
        if (result.grammarError) return vscode.window.showWarningMessage(result.grammarError);
        const lines = [doc.uri.fsPath+'  ·  '+result.summary.frontend+'  ·  '+result.nodes.length+' 节点',
            '位置为原文件的行和列，从 1 开始。方括号内为同一范围的编辑器 AST 节点。',''];
        const {adaptations,diagnostics,contextNotes=[]} = result.summary;
        if (adaptations?.sourceOnly) {
            lines.push('仅源码语法 · 本次构建未覆盖此文件，宏分支和平台依赖未经编译确认。');
            if (adaptations.views>1) lines.push('分支视图 '+adaptations.views+' 份');
        }
        if (adaptations?.originalDiagnostics)
            lines.push('初始解析 '+adaptations.originalDiagnostics+' 条诊断，当前语法树 '+diagnostics.length+' 条。');
        for (const d of diagnostics) lines.push(d.category+'  '+d.span.join(',')+'  '+d.message);
        for (const d of contextNotes) lines.push('上下文  '+d.span.join(',')+'  '+d.message);
        const depths = [];
        for (const node of result.nodes) {
            const depth = node.parent===null ? 0 : depths[node.parent]+1;
            depths.push(depth);
            const label = node.kind==='terminal' ? JSON.stringify(node.attributes.expandedText??node.spelling) :
                pick.editorAst ? node.kind+'  '+node.slot+(node.spelling?'  '+JSON.stringify(node.spelling):'') : node.kind;
            const attr = node.attributes;
            const span = node.start.line+':'+node.start.column+'–'+node.end.line+':'+node.end.column;
            lines.push(span.padEnd(20)+'  '.repeat(Math.min(depth,64))+label+
                (attr.entry?'  '+attr.entry:'')+(attr.target?'  '+attr.target:'')+
                (attr.view?'  #'+attr.view:'')+(attr.type?'  '+attr.type:'')+
                (attr.alternative?' #'+attr.alternative:'')+(attr.macro?'  ← '+attr.macro+(attr.argument?' (参数)':''):'')+
                (attr.sameRange?'  ['+attr.sameRange.join(', ')+']':''));
        }
        const view = await vscode.workspace.openTextDocument({language:'plaintext',content:lines.join('\n')});
        await vscode.window.showTextDocument(view,{viewColumn:vscode.ViewColumn.Beside,preview:true});
        return result.summary;
    } finally {
        cancel.dispose();
    }
}

function activate(context) {
    require('./background').register(context);
    log = vscode.window.createOutputChannel('Kwon C++');
    context.subscriptions.push(log);
    const query = require('./nativeNavigation').register(context,log,path.join(backend,'source_roots.json'));
    if (vscode.workspace.textDocuments.some(doc=>doc.languageId==='cpp'))
        return activateCpp(context,query);
    let cpp;
    const listener=vscode.workspace.onDidOpenTextDocument(doc=>{
        if (doc.languageId!=='cpp') return;
        listener.dispose();
        cpp=activateCpp(context,query);
    });
    context.subscriptions.push(listener);
    if (context.extensionMode===vscode.ExtensionMode.Test)
        return {get outlineTarget() { return cpp?.outlineTarget; }};
}

function activateCpp(context,query) {
    const viewport=outlineViewport(context);
    const tabs=require('./navigationTabs').arrangeTabs(context,[snapshots],query,text=>log.appendLine('[导航] '+text));
    context.subscriptions.push(vscode.commands.registerCommand('kwon.cpp.grammar',inspectGrammar));
    context.subscriptions.push(vscode.commands.registerCommand('kwon.cpp.buildActivity',inspectActivity));
    require('./frontend').register(context,{python,backend,selector,group});
    const changed = (doc,closed=false) => sessions.get(group(doc))?.changed(doc,closed);
    context.subscriptions.push(
        vscode.workspace.onDidChangeTextDocument(e=>{ if (e.contentChanges.length) changed(e.document); }),
        vscode.workspace.onDidCloseTextDocument(doc=>changed(doc,true)));
    require('./nativeProviders').register(context,selector,query,viewport,tabs);
    if (context.extensionMode===vscode.ExtensionMode.Test)
        return {get outlineTarget() { return viewport.target; }};
}

function deactivate() {
    for (const session of sessions.values()) session.dispose();
}
module.exports = {activate,deactivate};
