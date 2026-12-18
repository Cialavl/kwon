'use strict';
// Exercise the real VS Code provider using only the pinned toolchain and
// independently reviewed fixtures. No application workspace is required.
const vscode=require('vscode');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'../../build/mkvoc_type_probe');
const read=file=>JSON.parse(fs.readFileSync(file,'utf8'));
const key=file=>path.resolve(file).toLowerCase();

exports.run=async function(){
    const round=process.env.KWON_STL_ROUND;
    assert.match(round,/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/);
    const out=path.join(root,'f12-history',round+'-host.json');
    const report={vscode:vscode.version,round,passed:0,checks:[]};
    try{
        const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension=ext.packageJSON.version;
        const files=new Map();
        for(const {path:file,size} of read(path.join(root,'stdlib-f12/native/manifest.json')).files){
            const base=path.basename(file);
            assert.ok(!files.has(base),'Duplicate SDK filename '+base);
            assert.equal(fs.statSync(file).size,size,file);
            files.set(base,file);
        }
        const groups=new Map();
        const suites=['receiver','macro','local','scope','pair','dispatch','absent'];
        if(process.env.KWON_STL_BASELINE==='1') suites.push('baseline');
        for(const suite of suites){
            for(const row of read(path.resolve(__dirname,'../stl_'+suite+'_cases.json'))){
                const file=row.source[0];
                if(!groups.has(file)) groups.set(file,[]);
                groups.get(file).push({...row,suite});
            }
        }
        for(const [file,cases] of groups){
            let doc=await vscode.workspace.openTextDocument(vscode.Uri.file(files.get(file)));
            if(doc.languageId!=='cpp') doc=await vscode.languages.setTextDocumentLanguage(doc,'cpp');
            for(const {source,expected,suite} of cases){
                const [,line,col,word]=source;
                assert.equal(doc.lineAt(line-1).text.slice(col-1,col-1+word.length),word);
                const pos=new vscode.Position(line-1,col-1+Math.floor(word.length/2));
                const hits=await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,pos);
                const actual=hits.map(hit=>{
                    const at=(hit.targetSelectionRange||hit.range).start;
                    return [key((hit.targetUri||hit.uri).fsPath),at.line+1,at.character+1];
                }).sort();
                const wanted=expected.map(([f,l,c])=>[key(files.get(f)),l,c]).sort();
                const ok=JSON.stringify(actual)===JSON.stringify(wanted);
                if(ok) report.passed++;
                report.checks.push({source,suite,ok,actual,expected:wanted});
            }
        }
        assert.equal(report.passed,report.checks.length);
    }catch(e){
        report.error=String(e.stack||e);
        throw e;
    }finally{
        fs.writeFileSync(out,JSON.stringify(report,null,2));
    }
};
