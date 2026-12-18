'use strict';
// Exercise the installed Kwon provider in an isolated VS Code host.
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const assert = require('node:assert/strict');
const dir = path.resolve(__dirname,'../../build/modern_cpp_compare');
const source = path.resolve('C:/Cpp_Libs/llvm/STL-vs-2022-17.14/tests/std');
const checks = {
    P0896R4_views_drop: [[197,'r'],[433,'CanDifference'],[445,'yes'],[481,'test_one']],
    P0896R4_views_join: [[124,'r'],[541,'val'],[549,'Immovable'],[624,'x']],
    P2164R9_views_enumerate: [[125,'r'],[618,'call'],[652,'some_ints']],
    P2321R2_views_zip: [[46,'Type1Size','clang'],[104,'reference_tuple_type'],[105,'smallest_array_size'],
        [308,'zipped_range'],[715,'get_element_span'],[773,'call'],[808,'get_element_span'],[815,'get_element_span'],
        [831,'get_underlying_element_array'],[836,'get_underlying_element_array']],
    P2321R2_views_zip_transform: [[23,'IsConst'],[122,'itr'],[266,'maybe_as_const'],[647,'destValue'],[756,'call']],
    P2442R1_views_chunk: [[109,'r'],[551,'no'],[634,'test_one']],
    P0896R4_common_iterator: [[185,'input']],
    P0896R4_stream_iterators: [[42,'fromDefaultSentinel']],
    P2278R4_basic_const_iterator: [[263,'it']]
};

exports.run = async function() {
    const report = {vscode:vscode.version,cases:[]};
    try {
        const ext = vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
        await ext.activate();
        report.extension = ext.packageJSON.version;
        for (const [name,sites] of Object.entries(checks)) {
            const file = 'tests/'+name+'/test.cpp';
            const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(source,file)));
            assert.equal(doc.languageId,'cpp');
            const rows = {};
            for (const key of ['sbr','clang']) {
                rows[key] = JSON.parse(fs.readFileSync(path.join(dir,'runs',name,key+'.json'),'utf8')).rows;
            }
            for (const [line,word,only] of sites) {
                const candidates = new Set();
                for (const key of only ? [only] : ['sbr','clang']) {
                    for (const [l,col,w,targets] of rows[key]) {
                        if (l!==line || w!==word) continue;
                        for (const target of targets) {
                            const [dest,row,character] = key==='clang' ? [file,...target] : target;
                            candidates.add(JSON.stringify([col,dest,row,character]));
                        }
                    }
                }
                assert.equal(candidates.size,1,name+' '+line+' '+word);
                const [col,dest,row,character] = JSON.parse([...candidates][0]);
                const pos = new vscode.Position(line-1,col-1);
                assert.equal(doc.getText(doc.getWordRangeAtPosition(pos)),word);
                const hits = await vscode.commands.executeCommand('vscode.executeDefinitionProvider',doc.uri,pos);
                const actual = hits.map(h=>[(h.uri||h.targetUri).fsPath,(h.range||h.targetRange).start]);
                const ok = hits.length===1 && actual[0][0].toLowerCase()===path.join(source,dest).toLowerCase() &&
                    actual[0][1].isEqual(new vscode.Position(row-1,character-1));
                report.cases.push({file,line,col,word,dest,row,character,only,actual,ok});
            }
        }
        report.correct = report.cases.filter(x=>x.ok).length;
        assert.equal(report.correct,report.cases.length);
    } catch(e) {
        report.error = String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(dir,'host.json'),JSON.stringify(report,null,2));
    }
};
