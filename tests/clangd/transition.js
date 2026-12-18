'use strict';
// The same signature has moved in different MKUI releases. Resolve each
// anchor from the input snapshot, independently of the navigation results.
const assert=require('node:assert/strict');
const fs=require('node:fs');

function anchor(file,needle){
    const rows=fs.readFileSync(file,'utf8').replace(/^\uFEFF/,'').split('\n');
    const lines=rows.flatMap((row,i)=>row.includes(needle)?[i]:[]);
    assert.equal(lines.length,1,'expected one '+needle+' in '+file);
    const line=lines[0], character=rows[line].indexOf('transition');
    return {line,character};
}

function transition(caller,header,body){
    return {
        calls:['options','placement'].map(arg=>anchor(caller,'->transition('+arg+')')),
        declaration:anchor(header,'void transition(ChildPlacement placement);'),
        definition:anchor(body,'void WindowCore::Impl::transition(ChildPlacement placement) {')
    };
}
module.exports={transition};
