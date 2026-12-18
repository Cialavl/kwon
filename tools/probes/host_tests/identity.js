'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../../mkvoc/code');
const out = path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const result = {vscode:vscode.version,checks:[]};

async function expect(file,line,needle,word,expected,at,op='executeDefinitionProvider') {
    const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,file)));
    const text=doc.lineAt(line-1).text;
    const prefix=text.indexOf(needle);
    assert.ok(prefix>=0 && needle.includes(word),file+' '+line);
    const pos=new vscode.Position(line-1,prefix+needle.indexOf(word));
    const hits=await vscode.commands.executeCommand('vscode.'+op,doc.uri,pos);
    assert.equal(hits.length,1,file+' '+line+' '+needle);
    const hit=hits[0],dest=(hit.uri||hit.targetUri).fsPath;
    const location=(hit.range||hit.targetSelectionRange||hit.targetRange).start;
    assert.equal(path.basename(dest),expected);
    assert.equal(location.line+1,at);
    const row=fs.readFileSync(dest,'utf8').replace(/^\uFEFF/,'').split(/\r?\n/)[location.line];
    assert.ok(row.slice(location.character).startsWith(word));
    result.checks.push({file,line,needle,dest,at,op});
}

exports.run=async function() {
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    await ext.activate();
    result.version=ext.packageJSON.version;
    try {
        const demucs='backend/models/torch/demucs/htdemucs/htdemucs.cpp';
        for (const line of [35,48,74,111,138]) {
            await expect(demucs,line,'Tensor DemucsLayers::','Tensor','TensorBody.h',93);
        }
        await expect(demucs,35,'Tensor &x','Tensor','htdemucs.ixx',25);
        await expect('backend/inference/backends/torch/training/gsv/dataset/prepare_dataset.cpp',71,
            'Module&','Module','module.h',88);
        await expect('app/cli/commands/workshop.cpp',53,'path&','path','filesystem',615);
        await expect('backend/inference/backends/onnxruntime/onnxruntime_api.ixx',27,
            'Session','Session','onnxruntime_api.ixx',58);
        const api='backend/models/detail/audio_batch_api.ixx',body='backend/models/torch/uvr/hp2/uvr_hp2.cpp';
        const name='list_uvr_presets';
        await expect(api,39,name,name,'uvr_hp2.cpp',333);
        await expect(body,333,name,name,'audio_batch_api.ixx',39);
        await expect(body,500,name,name,'uvr_hp2.cpp',333,'executeImplementationProvider');
    } catch (e) {
        result.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(out,'identity.json'),JSON.stringify(result,null,2));
    }
};
