'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vscode = require('vscode');
const out = path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const command = (name,...args)=>vscode.commands.executeCommand(name,...args);
const wait = ms=>new Promise(resolve=>setTimeout(resolve,ms));
const result = {vscode:vscode.version,checks:[],events:[]};

exports.run = async function() {
    const file=path.join(out,'outline-edge.cpp');
    const lines=Array(481).fill('');
    lines[240]='void middle() {}';
    fs.writeFileSync(file,lines.join('\n'));
    const extension=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    const api=await extension.activate();
    result.version=extension.packageJSON.version;
    const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(file));
    const editor=await vscode.window.showTextDocument(doc,{preview:false});
    const view=()=>[editor.visibleRanges[0].start.line,editor.visibleRanges.at(-1).end.line];
    const listener=vscode.window.onDidChangeTextEditorSelection(event=>{
        if (event.textEditor===editor) result.events.push([event.kind,event.selections[0].active.line,
            event.selections[0].active.character,view()]);
    });
    try {
        const symbols=await command('vscode.executeDocumentSymbolProvider',doc.uri);
        const symbol=symbols.find(s=>s.name.startsWith('middle'));
        assert.ok(symbol);
        const pos=symbol.selectionRange.start;
        assert.deepEqual([pos.line,pos.character],[240,5]);
        await command('outline.focus');
        await wait(1600);
        for(const edge of ['first','top','last','bottom','middle']){
            const height=view()[1]-view()[0];
            assert.ok(height>8 && height<230);
            const distance={first:0,top:1,last:height,bottom:height-1,middle:Math.floor(height*.4)};
            const start=pos.line-distance[edge];
            const caret=new vscode.Position(pos.line,0);
            editor.selection=new vscode.Selection(caret,caret);
            editor.revealRange(new vscode.Range(start,0,start,0),vscode.TextEditorRevealType.AtTop);
            await wait(450);
            assert.equal(api.outlineTarget,undefined);
            const delta=start-view()[0];
            if (delta) {
                await command('workbench.action.focusActiveEditorGroup');
                await command('editorScroll',{to:delta>0?'down':'up',by:'line',value:Math.abs(delta),revealCursor:false});
                await wait(350);
            }
            await command('outline.focus');
            await command('list.focusFirst');
            await wait(140);
            const before=view();
            // On a cold extension host the tree can still be filling in.
            for (let attempt=0;attempt<5 && !editor.selection.active.isEqual(pos);attempt++) {
                await command('outline.focus');
                await command('list.focusFirst');
                await wait(160);
                await command('list.select');
                await wait(230);
            }
            await wait(650);
            const after=view();
            const centered=Math.abs((after[0]+after[1])/2-pos.line)<2.5;
            result.checks.push({edge,before,after,centered,position:editor.selection.active,mark:api.outlineTarget});
            assert.ok(editor.selection.active.isEqual(pos));
            assert.ok(editor.selection.isEmpty);
            assert.ok(api.outlineTarget?.isEqual(doc.lineAt(pos.line).range));
            if (edge==='middle') assert.deepEqual(after,before);
            else {
                assert.ok(Math.min(pos.line-before[0],before[1]-pos.line)<=2);
                assert.ok(centered,JSON.stringify(result.checks));
            }
        }
        await command('workbench.action.focusActiveEditorGroup');
        await command('cursorRight');
        await wait(250);
        assert.equal(api.outlineTarget,undefined);
        result.cleared=true;
    } catch (error) {
        result.error=String(error.stack);
        throw error;
    } finally {
        listener.dispose();
        fs.writeFileSync(path.join(out,'outline-edge.json'),JSON.stringify(result,null,2));
    }
};
