'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const root=path.resolve(__dirname,'../../../mkvoc/code');
const build=path.resolve(__dirname,'../../build/mkvoc_type_probe');
const base=path.join(build,'voc-f12/overloads');
const result={vscode:vscode.version,checks:[]};
const key=(file,l,c)=>[path.resolve(root,file).toLowerCase(),l,c].join('|');

exports.run=async function() {
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    await ext.activate();
    result.version=ext.packageJSON.version;
    try {
        const files=fs.readdirSync(base,{recursive:true}).filter(f=>f.endsWith('.json'));
        for (const file of files.sort()) {
            const doc=await vscode.workspace.openTextDocument(path.resolve(root,file.slice(0,-5)));
            const {proof}=JSON.parse(fs.readFileSync(path.join(base,file),'utf8'));
            const requests=new Map();
            for (const [l,c,word,target,row,col] of proof) {
                const id=[l,c,word].join('|');
                if (!requests.has(id)) requests.set(id,{l,c,word,expected:[]});
                requests.get(id).expected.push(key(target,row,col));
            }
            for (const {l,c,word,expected} of requests.values()) {
                const pos=new vscode.Position(l,c);
                assert.ok(doc.lineAt(l).text.slice(c).startsWith(word));
                const hits=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,pos);
                const actual=hits.map(hit=>{
                    const start=(hit.range||hit.targetSelectionRange).start;
                    return key((hit.uri||hit.targetUri).fsPath,start.line,start.character);
                });
                result.checks.push({file,l,c,word,actual});
                assert.deepEqual(actual.sort(),expected.sort(),file+' '+(l+1)+' '+word);
            }
        }
        assert.equal(result.checks.length,87);
        assert.equal(result.checks.filter(t=>t.actual.length===1).length,61);
    } catch(e) {
        result.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(build,'voc-editor/overloads.json'),JSON.stringify(result,null,2));
    }
};
