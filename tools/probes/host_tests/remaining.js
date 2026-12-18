'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const root = path.resolve(__dirname,'../../../mkvoc/code');
const out = path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const results = {checks:[],vscode:vscode.version};
const command = (name,...args)=>vscode.commands.executeCommand('vscode.'+name,...args);

async function check(file,sites) {
    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(root,file)));
    const legend = await command('provideDocumentSemanticTokensLegend',doc.uri);
    const stream = await command('provideDocumentSemanticTokens',doc.uri);
    const tokens = new Map();
    let l=0,c=0;
    for (let i=0;i<stream.data.length;i+=5) {
        const d=stream.data;
        l+=d[i];
        c=(d[i]?0:c)+d[i+1];
        tokens.set(doc.offsetAt(new vscode.Position(l,c)),[legend.tokenTypes[d[i+3]],d[i+4]]);
    }
    for (const [line,col,name,role,filename,rows,spelling] of sites) {
        const pos = new vscode.Position(line-1,col-1);
        const id = file+' '+line+' '+name;
        assert.equal(doc.getText(doc.getWordRangeAtPosition(pos)),name,id);
        const token = tokens.get(doc.offsetAt(pos));
        assert.equal(token?.[0],role,id);
        if (file.endsWith('/dataset.cpp')) assert.ok(token[1]&32,id);
        const locs = await command('executeDefinitionProvider',doc.uri,pos);
        const matches = [];
        for (const hit of locs) {
            const dest = (hit.uri||hit.targetUri).fsPath;
            const at = (hit.range||hit.targetSelectionRange||hit.targetRange).start;
            const text = fs.readFileSync(dest,'utf8').replace(/^\uFEFF/,'').split(/\r?\n/)[at.line];
            assert.ok(text.slice(at.character).startsWith(spelling||name),id);
            if (filename) assert.equal(path.basename(dest),filename,id);
            matches.push([dest,at.line+1,at.character+1]);
        }
        assert.deepEqual(matches.map(m=>m[1]).sort((a,b)=>a-b),rows,id);
        results.checks.push({file,line,col,name,role,spelling,matches});
    }
}

exports.run = async function () {
    try {
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        results.version=ext.packageJSON.version;
        await check('app/gui/pages/longcat/clone/pages_studio.cpp',[
            [752,7,'marginX','property','layout.cppm',[441,559]],
            [753,7,'marginY','property','layout.cppm',[441,559]]]);
        await check('app/gui/windows/page_catalog.ixx',[
            [68,71,'root','property','builder.cppm',[407]],
            [69,58,'children','property','builder.cppm',[429]],
            [73,23,'destination','variable',null,[35,44,72,78,155,175,228,254,255,256,420]],
            [75,19,'bind','method','synthesis_api.ixx',[325]],
            [77,19,'bind','method',null,[47,56,89,90,199,250,281,284,300,476]]]);
        const training='backend/inference/backends/torch/training/';
        await check(training+'gsv/dataset/prepare_dataset.cpp',[
            [66,29,'library','parameter','library.h',[994],'m']]);
        await check(training+'gsv/sovits/s2_checkpoint.cpp',[
            [114,29,'library','parameter','library.h',[994],'m'],
            [118,52,'library','parameter','library.h',[1057],'m']]);
        await check(training+'rvc/dataset/dataset.cpp',[
            [909,19,'open','function','fcntl.h',[181]],
            [909,39,'write','parameter','dataset.cpp',[895]],
            [909,78,'O_CLOEXEC','macro','fcntl-linux.h',[142]],
            [911,13,'flock','function','file.h',[50]],
            [911,29,'write','parameter','dataset.cpp',[895]],
            [911,37,'LOCK_EX','macro','file.h',[41]],
            [911,47,'LOCK_SH','macro','file.h',[40]],
            [911,58,'LOCK_NB','macro','file.h',[45]],
            [912,9,'close','function','unistd.h',[358]],
            [921,9,'close','function','unistd.h',[358]]]);
        await check('backend/models/torch/gsv/common/t2s/t2s_attention.cpp',[
            [65,29,'library','parameter','library.h',[994],'m']]);
        await check('backend/models/torch/longcat/longcat_3.5b/dit/aoti_static/dit_lt256_wrapper.cpp',[
            [897,19,'float32','macro','shim.h',[78],'aoti_torch_dtype_float32'],
            [898,20,'cpu','macro','shim.h',[61],'aoti_torch_device_type_cpu'],
            [899,20,'strided','macro','shim.h',[94],'aoti_torch_layout_strided']]);
        assert.equal(results.checks.length,24);
    } catch (e) {
        results.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(out,'remaining.json'),JSON.stringify(results,null,2));
    }
};
