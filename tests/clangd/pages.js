'use strict';
// Find editor checks in the current sources without using historical coordinates.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {adapter}=require('./dev');
const {key}=require(path.join(adapter,'clangd'));

async function pages(client,root){
    const file=path.join(root,'app/gui/pages/gsv/synthesis/pages_gsv.cpp');
    const header=path.join(root,'app/gui/components/components_api.ixx');
    const source=fs.readFileSync(file,'utf8');
    const lines=source.split('\n');
    const draw=lines.findIndex(s=>s.includes('void GsvPage::draw('));
    const call=lines.findIndex(s=>s.includes('apply_button_style(cancel,'));
    const definition=fs.readFileSync(header,'utf8').split('\n').findIndex(s=>s.includes('void apply_button_style('));
    assert.ok(draw>=0 && call>draw && definition>=0);
    const token={isCancellationRequested:false,onCancellationRequested:()=>({dispose(){}})};
    const position={line:call,character:lines[call].indexOf('apply_button_style')+2};
    const start=Date.now();
    const deadline=setTimeout(()=>client.dispose(new Error('dev editor check exceeded 3 minutes')),180000);
    client.update(file,1,source,false);
    try {
        const [symbols,tokens,hits]=await Promise.all([
            client.query('outline',file,1,null,token),
            client.query('tokens',file,1,null,token),
            client.query('definition',file,1,position,token)
        ]);
        function flatten(rows){return rows.flatMap(r=>[r,...flatten(r.children || [])]);}
        const outline=flatten(symbols);
        const method=outline.find(r=>r.selectionRange.start.line===draw && r.name.includes('draw'));
        assert.ok(method && method.range.end.line>=call,'missing GsvPage::draw');
        assert.ok(tokens instanceof Uint32Array && tokens.length>0);
        assert.equal(hits.length,1);
        assert.equal(key(hits[0].path),key(header));
        assert.equal(hits[0].range.start.line,definition);
        return {file,symbols:outline.length,name:method.name,line:draw+1,tokens:tokens.length/5,
            call:call+1,target:hits[0].path,lineOfDefinition:definition+1,ms:Date.now()-start};
    } finally {
        clearTimeout(deadline);
        if (!client.stopped) client.close(file);
    }
}
module.exports={pages};
