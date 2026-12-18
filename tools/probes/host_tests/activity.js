'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const root=path.resolve(__dirname,'../..');
const base=path.join(root,'codebuild');
const result=path.join(root,'build/opencv-5.1.0/f12/activity-host.json');
exports.run=async function () {
    const report={vscode:vscode.version,checks:[]};
    try {
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.version=ext.packageJSON.version;
        assert.equal(report.version,'0.9.1');
        assert.equal(vscode.workspace.workspaceFolders[0].uri.fsPath.toLowerCase(),base.toLowerCase());
        const show=async f=>{
            const doc=await vscode.workspace.openTextDocument(path.join(base,f));
            if(doc.languageId!=='cpp')await vscode.languages.setTextDocumentLanguage(doc,'cpp');
            return vscode.window.showTextDocument(doc,{preview:false});
        };
        const check=async (editor,line,word,status)=>{
            const row=editor.document.lineAt(line-1).text;
            const cursor=row.indexOf(word);
            assert.ok(cursor>=0,word+' in '+row);
            const pos=new vscode.Position(line-1,cursor+1);
            editor.selection=new vscode.Selection(pos,pos);
            const data=await vscode.commands.executeCommand('kwon.cpp.buildActivity');
            report.checks.push([path.basename(editor.document.fileName),line,data?.status,data?.source,data?.targets]);
            assert.equal(data?.status,status);
            return pos;
        };
        const navigate=async (editor,pos)=>{
            const items=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',editor.document.uri,pos);
            return items.map(item=>[path.basename((item.uri||item.targetUri).fsPath),(item.range||item.targetSelectionRange).start.line+1]);
        };
        let editor=await show('apps/version/opencv_version.cpp');
        const settings=vscode.workspace.getConfiguration('kwon.cpp',editor.document.uri);
        assert.equal(settings.get('buildDirectory'),'');
        assert.equal(settings.get('target'),'');
        const versionPos=await check(editor,60,'CommandLineParser','varies');
        assert.deepEqual(await navigate(editor,versionPos),[['utility.hpp',930]]);
        await check(editor,59,'ifndef','control');
        editor=await show('modules/stitching/llvm/blenders.cpp');
        const disabled=await check(editor,51,'Weight','inactive');
        assert.deepEqual(await navigate(editor,disabled),[]);
        editor=await show('modules/core/include/opencv2/core/mat.hpp');
        const macro=await check(editor,97,'CV_EXPORTS','active');
        const hits=await navigate(editor,macro);
        report.hits=hits;
        assert.deepEqual(hits,[['cvdef.h',413]]);
        editor=await show('modules/core/include/opencv2/core/cvdef.h');
        await check(editor,413,'CV_EXPORTS','active');
        await check(editor,420,'CV_EXPORTS','inactive');
        report.ok=true;
    } catch(error) {
        report.error=String(error.stack||error);
        throw error;
    } finally {
        fs.writeFileSync(result,JSON.stringify(report,null,2));
    }
};