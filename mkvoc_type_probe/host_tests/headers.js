'use strict';
// Isolate the user's single-source reproducer. No project commands are invoked.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const repo=path.resolve(__dirname,'../..');
const base=path.join(repo,'build/mkui_type_probe/workspace-host');
const source=path.resolve(repo,'../mkvoc/code/backend/inference/backends/torch');
const include=path.resolve('C:/Cpp_Libs/mt/lib/Release/libtorch/include');
exports.run=async function() {
    const report={vscode:vscode.version,checks:[]};
    try {
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.version=ext.packageJSON.version;
        const dir=fs.mkdtempSync(path.join(base,'workspace','torch-'));
        for (const file of ['script.h','script.cpp'])
            fs.copyFileSync(path.join(source,file),path.join(dir,file));
        const file=path.join(dir,'script.cpp');
        fs.writeFileSync(path.join(dir,'compile_commands.json'),JSON.stringify([{
            file,directory:dir,arguments:['cl.exe','/std:c++latest','/DNOMINMAX','/DNDEBUG',
                '/external:I'+include,'/external:I'+path.join(include,'torch/csrc/api/include')]
        }]));
        const d=await vscode.workspace.openTextDocument(vscode.Uri.file(file));
        const check=async(text,expected,line)=>{
            const start=d.getText().indexOf(text);
            assert.ok(start>=0,text);
            const begin=Date.now();
            const result=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',
                d.uri,d.positionAt(start+2));
            const targets=result.map(h=>[(h.uri||h.targetUri).fsPath.toLowerCase(),
                (h.range||h.targetSelectionRange).start.line+1]);
            report.checks.push({text,targets,ms:Date.now()-begin});
            assert.deepEqual(targets,[[expected.toLowerCase(),line]],text);
        };
        await check('<torch/script.h>',path.join(include,'torch/script.h'),1);
        await check('"script.h"',path.join(dir,'script.h'),1);
        const jit=path.join(include,'torch/csrc/jit');
        await check('Module load_script',path.join(jit,'api/module.h'),88);
        await check('eval()',path.join(jit,'api/module.h'),188);
        await check('load(*native_path',path.join(jit,'serialization/import.h'),95);
        await check('load(input',path.join(jit,'serialization/import.h'),79);
    } catch(e) {
        report.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(base,'headers-report.json'),JSON.stringify(report,null,2));
    }
};
