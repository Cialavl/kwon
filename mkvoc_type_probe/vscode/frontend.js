'use strict';
// Manual only. The long-running compiler never shares the editor query queue.
const vscode = require('vscode');
const path = require('node:path');
const {spawn} = require('node:child_process');

function launch(python,backend,request,token,jobs) {
    return new Promise((resolve,reject)=>{
        const child = spawn(python,['-E','-s','-B','-X','utf8',path.join(backend,'msvc_frontend.py')], {
            cwd:backend,windowsHide:true,stdio:['pipe','pipe','pipe']
        });
        const chunks = [], errors = [];
        const cancel = ()=>child.stdin.end();
        jobs.add(cancel);
        const subscription = token.onCancellationRequested(cancel);
        child.stdout.on('data',data=>chunks.push(data));
        child.stderr.on('data',data=>errors.push(data));
        child.on('error',reject);
        child.stdin.on('error',error=>{ if (error.code!=='EPIPE') reject(error); });
        child.on('close',code=>{
            jobs.delete(cancel);
            subscription.dispose();
            if (token.isCancellationRequested) return resolve({cancelled:true});
            if (code!==0) return reject(new Error(Buffer.concat(errors).toString('utf8') || 'MSVC helper failed'));
            try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
            catch (e) { reject(e); }
        });
        child.stdin.write(JSON.stringify(request)+'\n');
        if (token.isCancellationRequested) cancel();
    });
}

function register(context,{python,backend,selector,group}) {
    const diagnostics = vscode.languages.createDiagnosticCollection('kwon-msvc');
    const output = vscode.window.createOutputChannel('Kwon MSVC');
    const jobs = new Set();
    const inspected = new Map();
    let current;
    function changed(doc) {
        diagnostics.delete(doc.uri);
        inspected.delete(doc.uri.toString());
        if (current===doc) for (const stop of jobs) stop();
    }

    async function run(inspect) {
        const editor = vscode.window.activeTextEditor;
        if (!editor || !vscode.languages.match(selector,editor.document) || !vscode.workspace.isTrusted) return;
        if (current) {
            vscode.window.showWarningMessage('Kwon 正在检查另一个请求。请等待或取消当前检查。');
            return;
        }
        const doc = editor.document;
        const request = {text:doc.getText(),path:doc.uri.fsPath,snapshot:group(doc) === 'snapshot'};
        const version = doc.version;
        let expr;
        if (inspect) {
            const range = editor.selection.isEmpty ? doc.getWordRangeAtPosition(editor.selection.active) : editor.selection;
            if (!range) {
                vscode.window.showInformationMessage('请选中一个 C++ 表达式，或将光标放在变量名上。');
                return;
            }
            request.selection = [doc.offsetAt(range.start),doc.offsetAt(range.end)];
            expr = doc.getText(range);
        } else diagnostics.delete(doc.uri);
        current = doc;
        try {
            const result = await vscode.window.withProgress({
                title:inspect?'Kwon 正在查询 MSVC 表达式类型':'Kwon 正在运行 MSVC /Zs',
                location:vscode.ProgressLocation.Notification,cancellable:true
            },(_,token)=>launch(python,backend,request,token,jobs));
            if (doc.isClosed || doc.version!==version || result.cancelled) return;
            output.appendLine('\n'+doc.uri.fsPath+'  [MSVC '+(result.version || '')+']');
            if (result.log) output.appendLine(result.log.trimEnd());
            if (result.error) throw new Error(result.error);
            if (inspect) {
                const message = 'decltype('+expr+') = '+result.type;
                output.appendLine(message);
                const range = new vscode.Range(...request.selection.map(index=>doc.positionAt(index)));
                inspected.set(doc.uri.toString(),{version,range,message});
                vscode.window.showInformationMessage(message);
                return result.type;
            }
            const entries = result.items.map(item=>{
                const start = doc.validatePosition(new vscode.Position(item.line,item.character));
                const word = doc.getWordRangeAtPosition(start);
                const range = word || doc.validateRange(new vscode.Range(start,start.translate(0,1)));
                const severity = item.severity==='warning' ? vscode.DiagnosticSeverity.Warning : vscode.DiagnosticSeverity.Error;
                const diag = new vscode.Diagnostic(range,item.message,severity);
                diag.source = 'Kwon MSVC';
                diag.code = item.code;
                return diag;
            });
            diagnostics.set(doc.uri,entries);
            if (result.exitCode!==0) {
                if (!entries.some(d=>d.severity===vscode.DiagnosticSeverity.Error)) output.show(true);
                vscode.window.showWarningMessage('MSVC 检查未通过，详见“问题”和“Kwon MSVC”输出。');
            } else {
                vscode.window.setStatusBarMessage('Kwon MSVC 检查通过，耗时 '+result.elapsed+' 秒，警告 '+entries.length+' 条',6000);
            }
            return result.exitCode;
        } catch (e) {
            output.appendLine(String(e));
            output.show(true);
            vscode.window.showErrorMessage('Kwon MSVC  '+e.message);
        } finally { current = undefined; }
    }

    context.subscriptions.push(output,diagnostics,{dispose:()=>{for (const stop of jobs) stop();}},
        vscode.workspace.onDidChangeTextDocument(e=>{if (e.contentChanges.length) changed(e.document);}),
        vscode.workspace.onDidCloseTextDocument(changed),
        vscode.languages.registerHoverProvider(selector,{
            provideHover(doc,pos) {
                const row = inspected.get(doc.uri.toString());
                if (!row || row.version!==doc.version || !row.range.contains(pos)) return;
                const content = new vscode.MarkdownString('**MSVC**\n\n');
                content.appendCodeblock(row.message,'cpp');
                return new vscode.Hover(content,row.range);
            }
        }),
        vscode.commands.registerCommand('kwon.cpp.check',()=>run(false)),
        vscode.commands.registerCommand('kwon.cpp.inspectType',()=>run(true)));
}

module.exports = {register};
