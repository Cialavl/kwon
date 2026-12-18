'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const root=path.resolve(__dirname,'../..');
const base=path.join(root,'codebuild');
const result=path.join(root,'build/opencv-5.1.0/f12/activity093-final-host.json');

exports.run=async function () {
    const report={vscode:vscode.version,trees:[],checks:[]};
    try {
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.version=ext.packageJSON.version;
        assert.equal(report.version,'0.9.3');
        assert.equal(vscode.workspace.workspaceFolders[0].uri.fsPath.toLowerCase(),base.toLowerCase());
        const cmd=(name,...args)=>vscode.commands.executeCommand(name,...args);
        const show=async file=>{
            const doc=await vscode.workspace.openTextDocument(path.join(base,file));
            if(doc.languageId!=='cpp')await vscode.languages.setTextDocumentLanguage(doc,'cpp');
            return vscode.window.showTextDocument(doc,{viewColumn:vscode.ViewColumn.One,preview:false});
        };
        async function ast(file,frontend,visible) {
            await show(file);
            const summary=await cmd('kwon.cpp.grammar','editorAst');
            assert.ok(summary,file);
            const preview=vscode.window.activeTextEditor.document;
            const text=preview.getText();
            report.trees.push([file,summary.frontend,summary.nodes,summary.diagnostics.length,summary.contextNotes.length]);
            assert.equal(preview.languageId,'plaintext');
            assert.equal(summary.frontend,frontend);
            assert.equal(summary.diagnostics.length,0);
            assert.ok(summary.nodes>1);
            for(const word of visible)assert.ok(text.includes(word),word);
            await cmd('workbench.action.closeActiveEditor');
        }
        async function check(editor,line,word,state,expected) {
            const doc=editor.document;
            const col=doc.lineAt(line-1).text.indexOf(word);
            assert.ok(col>=0,word);
            const pos=new vscode.Position(line-1,col+1);
            editor.selection=new vscode.Selection(pos,pos);
            const info=await cmd('kwon.cpp.buildActivity');
            const hits=await cmd('vscode.executeDefinitionProvider',doc.uri,pos);
            const outputs=hits.map(i=>[path.basename((i.uri||i.targetUri).fsPath),(i.range||i.targetSelectionRange).start.line+1]);
            report.checks.push([word,info?.status,info?.targets,outputs]);
            assert.equal(info?.status,state);
            assert.deepEqual(outputs.sort((a,b)=>a[1]-b[1]),expected);
            return info;
        }
        const version='apps/version/opencv_version.cpp';
        await ast(version,'libclang',['BuildTarget','opencv_version_win32','FUNCTION_DECL']);
        let editor=await show(version);
        const active=await check(editor,60,'CommandLineParser','varies',[['utility.hpp',930]]);
        assert.deepEqual(active.targets,['opencv_version']);
        await ast('modules/features/include/opencv2/features2d.hpp','tree-sitter-cpp',['仅源码语法','上下文','#error']);
        await ast('modules/dnn/test/test_onnx_conformance_layer_filter__cuda_denylist.inl.hpp','cxx-frontend@1.1.27',['test_argmax_default_axis_ex']);
        editor=await show('modules/core/include/opencv2/core/private/cv_cpu_include_simd_declarations.hpp');
        await check(editor,23,'__CV_CAT','active',[['cvdef.h',85]]);
        editor=await show('modules/core/test/test_intrin128.simd.hpp');
        await check(editor,7,'opencv2/core/hal/intrin.hpp','varies',[['intrin.hpp',1]]);
        await check(editor,19,'test_intrin_utils.hpp','active',[['test_intrin_utils.hpp',1]]);
        editor=await show('modules/stitching/llvm/blenders.cpp');
        await check(editor,51,'Weight','inactive',[]);
        report.ok=true;
    } catch(error) {
        report.error=String(error.stack||error);
        throw error;
    } finally {
        fs.writeFileSync(result,JSON.stringify(report,null,2));
    }
};
