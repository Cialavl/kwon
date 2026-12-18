'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vscode=require('vscode');
const root=path.resolve(__dirname,'../../../mkvoc/code');
const out=path.resolve(__dirname,'../../build/mkvoc_type_probe/voc-editor');
const main=path.join(root,'app/cli/commands/separation.cpp');
const command=(id,...args)=>vscode.commands.executeCommand(id,...args);
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const active=()=>vscode.window.activeTextEditor;
const group=()=>vscode.window.tabGroups.activeTabGroup;
const result={checks:[]};

async function check(line,word,file,expected,open=false) {
    for(let i=0;i<100 && active()?.document.languageId!=='cpp';i++) await wait(25);
    const editor=active(), doc=editor.document;
    assert.equal(doc.languageId,'cpp',doc.fileName);
    const col=[...doc.lineAt(line-1).text.matchAll(/\b[A-Za-z_]\w*\b/g)]
        .filter(m=>m[0]===word).at(-1)?.index??-1;
    assert.ok(col>=0,word);
    const pos=new vscode.Position(line-1,col+1);
    editor.selection=new vscode.Selection(pos,pos);
    const hits=await command('vscode.executeDefinitionProvider',doc.uri,pos);
    const targets=hits.map(h=>[(h.uri||h.targetUri).fsPath,(h.range||h.targetSelectionRange).start]);
    result.checks.push({source:path.basename(doc.fileName),line,word,targets,open});
    assert.equal(targets.length,1,word);
    const [[target,at]]=targets;
    assert.equal(path.basename(target),file);
    assert.equal(at.line+1,expected);
    if (doc.fileName!==main && file!=='corecrt_wstdio.h')
        assert.equal(path.dirname(doc.fileName),path.dirname(target));
    if (!open) return;
    // Let the workbench finish switching the language on extensionless
    // headers before issuing the editor command at this position.
    await wait(300);
    assert.equal(active().document.fileName,doc.fileName);
    assert.ok(active().selection.active.isEqual(pos));
    const previous=group().tabs.map(t=>t.input.uri.fsPath);
    await command('kwon.cpp.goToDefinition');
    await wait(350);
    for (let n=0;n<80 && (active()?.document.fileName!==target ||
             !active().selection.active.isEqual(at));n++) await wait(50);
    result.checks.at(-1).arrival=[active()?.document.fileName,active()?.selection.active];
    assert.equal(active().document.fileName,target);
    assert.ok(active().selection.active.isEqual(at));
    assert.equal(active().document.getText(active().document.getWordRangeAtPosition(at)),word);
    // A deliberately kept source must survive a cross-file SDK jump.
    result.checks.at(-1).tabs=group().tabs.map(t=>[t.label,t.isPreview,t.isActive]);
    if (open==='preserve') {
        // With no workspace, a manually opened header is rooted in its
        // own directory. A sibling is a regular tab, not a Kwon preview.
        assert.deepEqual(group().tabs.map(t=>t.input.uri.fsPath),[...previous,target]);
        assert.ok(group().tabs.some(t=>t.input.uri.fsPath===doc.fileName && !t.isPreview));
    } else {
        assert.equal(group().tabs.length,2);
    }
    assert.equal(group().tabs[0].input.uri.fsPath,main);
    assert.equal(group().activeTab,group().tabs.at(-1));
    assert.equal(group().activeTab.isPreview,open!=='preserve');
    assert.equal(active().document.isDirty,false);
}

exports.run=async function() {
    const ext=vscode.extensions.getExtension('kwon-local.kwon-cpp-ifc');
    await ext.activate();
    result.version=ext.packageJSON.version;
    try {
        await vscode.window.showTextDocument(vscode.Uri.file(main),{preview:false});
        await wait(250);
        await check(42,'println','print',313,true);
        await check(10,'_HAS_CXX23','vcruntime.h',288);
        await check(18,'_CRT_PACKING','vadefs.h',18);
        await check(314,'stdout','corecrt_wstdio.h',37);
        await check(25,'_STD_BEGIN','yvals_core.h',1926);
        await check(347,'_STD_END','yvals_core.h',1929);
        await check(27,'_NODISCARD','vcruntime.h',318);
        await check(312,'_EXPORT_STD','yvals_core.h',989);
        await check(313,'format_string','format',2958);
        await check(314,'forward','type_traits',1623,true);
        await check(1623,'remove_reference_t','xtr1common',236);
        await command('workbench.action.navigateBack');
        await wait(550);
        assert.equal(path.basename(active().document.fileName),'print');
        await check(314,'_STD','yvals_core.h',1933,true);
        await check(1927,'_EXTERN_CXX_WORKAROUND','yvals_core.h',1919);
        await check(1931,'_END_EXTERN_CXX_WORKAROUND','yvals_core.h',1920);
        const sdk=path.dirname(active().document.fileName);
        for (const [file,line,word,target,dest,open] of [
            ['xstring',773,'_Mysize','xstring',517],
            ['unordered_map',108,'rehash','xhash',846],
            ['algorithm',1212,'_Count','algorithm',1211],
            ['xhash',842,'isnan','cmath',704],
            ['ranges',6719,'_Stride','ranges',6685],
            ['istream',236,'get','xlocnum',300],
            ['thread',314,'_Parse','format',3712],
            ['__msvc_ostream.hpp',262,'put','xlocnum',1247],
            ['__msvc_ostream.hpp',344,'put','xlocnum',1247],
            ['__msvc_ostream.hpp',362,'put','xlocnum',1252],
            ['__msvc_ostream.hpp',380,'put','xlocnum',1257],
            ['__msvc_ostream.hpp',398,'put','xlocnum',1262],
            ['__msvc_ostream.hpp',434,'put','xlocnum',1267],
            ['__msvc_ostream.hpp',452,'put','xlocnum',1272],
            ['xstring',780,'_Myptr','xstring',443],
            ['xstring',1373,'_Myptr','xstring',434],
            ['xstring',1970,'_Myptr','xstring',434],
            ['chrono',2718,'is_leap_second','chrono',2630],
            ['chrono',2719,'elapsed','chrono',2631],
            ['chrono',4895,'_On_conversion_spec','chrono',4844],
            ['__msvc_filebuf.hpp',198,'setp','streambuf',248],
            ['sstream',334,'setp','streambuf',248],
            ['istream',474,'rdbuf','ios',77],
            ['format',3108,'_Out','__msvc_ranges_tuple_formatter.hpp',862],
            ['__msvc_stdlib.hpp',488,'_i64toa_s','__msvc_stdlib.hpp',485],
            ['mdspan',604,'rank','mdspan',180],
            ['mdspan',419,'index_type','mdspan',51],
            ['list',175,'_Prev','list',290],
            ['forward_list',504,'_Next','forward_list',243],
            ['optional',345,'_Construct','optional',199],
            ['__msvc_chrono.hpp',277,'min','__msvc_chrono.hpp',210],
            ['ppltasks.h',1456,'_M_taskEventLogger','ppltasks.h',2101],
            ['complex',247,'_Add_x1','complex',141],
            ['ratio',94,'num','ratio',78],
            ['tuple',771,'_Myfirst','tuple',958],
            ['ranges',6163,'_Last_element','ranges',6106],
            ['expected',811,'error_type','expected',233],
            ['chrono',2483,'locate_zone','chrono',2450],
            ['xtree',986,'_Myhead','xtree',792],
            ['xtree',694,'_Right','xtree',338],
            ['format',814,'_Mbcurmax','__msvc_xlocinfo_types.hpp',34],
            ['atomic',2656,'fetch_xor','atomic',1655],
            ['xlocbuf',73,'partial','xlocale',577],
            ['scoped_allocator',36,'outer_allocator','scoped_allocator',206],
            ['barrier',98,'fetch_sub','atomic',1620],
            ['fstream',61,'c_str','filesystem',916],
            ['shared_mutex',217,'lock_shared','shared_mutex',141],
            ['utility',381,'first_type','utility',251],
            ['utility',399,'second','utility',518],
            ['complex',1992,'conj','complex',2104,true],
            ['xmemory',2532,'first_type','utility',251,'preserve']
        ]) {
            await vscode.window.showTextDocument(vscode.Uri.file(path.join(sdk,file)),{preview:open!=='preserve'});
            await check(line,word,target,dest,open);
        }
        const ucrt=path.dirname(result.checks.find(c=>c.word==='stdout').targets[0][0]);
        for (const [source,line,word,target,lines] of [
            ['istream',209,'get','xlocnum',[285,290,295,300,305,310,315,320,325,330,335]],
            ['random',1456,'max','limits',[513,558,602,647,692,738,782,827]],
            ['ranges',6634,'_Has_cache','ranges',[142,180]],
            ['ranges',6635,'_Get_cache','ranges',[146,184]],
            ['locale',217,'is','xlocale',[2660,2851]],
            ['atomic',1776,'fetch_and','atomic',[1299,1357,1415,1474]],
            ['atomic',1784,'fetch_or','atomic',[1306,1364,1422,1481]],
            ['atomic',1792,'fetch_xor','atomic',[1313,1371,1429,1488]],
            ['atomic',2613,'fetch_and','atomic',[1299,1357,1415,1474]],
            ['atomic',2637,'fetch_or','atomic',[1306,1364,1422,1481]],
            ['atomic',2674,'fetch_xor','atomic',[1313,1371,1429,1488]],
            ...[1291,1463].map(n=>['mdspan',n,'extents','mdspan',[562,718,945]]),
            ...[2994,2997].map(n=>['chrono',n,'from_utc','chrono',[2772,2807,2866]]),
            ['sstream',342,'pointer_to','xutility',[692,723]],
            ['sstream',561,'size_type','xmemory',[567,664]],
            ['unordered_map',422,'_Get_first','xmemory',[1562,1587]],
            ['flat_map',375,'keys','flat_map',[355]],
            ['flat_set',575,'_Is_sorted_maybe_unique','flat_set',[544]],
            ['format',3108,'out','format',[3098]],
            ['barrier',113,'intptr_t','vcruntime.h',[190]],
            ['ranges',1766,'filter_view','ranges',[1588]],
            ['ranges',4522,'base','xutility',[1961]],
            ['list',56,'_Next','list',[289]],
            ['list',67,'_Prev','list',[290]],
            ['flat_map',255,'keys','flat_map',[355]],
            ['chrono',2509,'to_sys','chrono',[1829]],
            ['chrono',2522,'to_sys','chrono',[1841]],
            ['mdspan',795,'is_always_strided','mdspan',[587,743,992]],
            ['algorithm',7406,'invoke','type_traits',[1796]],
            ['vector',2281,'_Unchecked_begin','vector',[1903]],
            ['vector',2903,'size','vector',[1920]],
            ['vector',2342,'size','vector',[1920]],
            ['vector',673,'_Alloc_proxy','xmemory',[1198,1231]],
            ['list',1517,'_Orphan_all','xmemory',[1196,1404]],
            ['forward_list',180,'_Getcont','xmemory',[1204,1320]],
            ...[427,449].map(n=>['safeint.h',n,'isInt','safeint_internal.h',[37,38,39,40,44,45,46,47,48,49]]),
            ...[1466,1495,2069].map(n=>['safeint_internal.h',n,'Cast','safeint_internal.h',[336,435]])
        ]) {
            const uri=vscode.Uri.file(path.join(source.endsWith('.h')?ucrt:sdk,source));
            const doc=await vscode.workspace.openTextDocument(uri);
            await vscode.window.showTextDocument(doc,{preview:true});
            const col=[...doc.lineAt(line-1).text.matchAll(/\b[A-Za-z_]\w*\b/g)]
                .find(match=>match[0]===word)?.index??-1;
            assert.ok(col>=0,word);
            const pos=new vscode.Position(line-1,col+1);
            const hits=await command('vscode.executeDefinitionProvider',doc.uri,pos);
            const targets=hits.map(h=>[path.basename((h.uri||h.targetUri).fsPath),
                (h.range||h.targetSelectionRange).start.line+1]).sort((a,b)=>a[1]-b[1]);
            result.checks.push({source,line,word,targets});
            assert.deepEqual(targets,lines.map(n=>[target,n]),source+' '+line);
        }
        const util=await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(sdk,'xutility')));
        await vscode.window.showTextDocument(util,{preview:true});
        const verifyAt=new vscode.Position(2062,util.lineAt(2062).text.indexOf('_Verify_range(')+1);
        const verify=await command('vscode.executeDefinitionProvider',util.uri,verifyAt);
        const choices=verify.map(h=>[path.basename((h.uri||h.targetUri).fsPath),
            (h.range||h.targetSelectionRange).start.line+1]).sort((a,b)=>a[1]-b[1]);
        result.checks.push({source:'xutility',line:2063,word:'_Verify_range',targets:choices});
        assert.deepEqual(choices,[['vector',208],['xutility',1537]]);
        const builtin=util.lineAt(652).text.indexOf('__builtin_launder');
        assert.ok(builtin>=0);
        const ref=await command('vscode.executeDefinitionProvider',util.uri,new vscode.Position(652,builtin+1));
        result.checks.push({source:'xutility',line:653,word:'__builtin_launder',targets:ref});
        assert.deepEqual(ref,[]);
        const atom=await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(sdk,'atomic')));
        await vscode.window.showTextDocument(atom,{preview:true});
        const storeAt=new vscode.Position(2164,atom.lineAt(2164).text.indexOf('store(')+1);
        const storage=await command('vscode.executeDefinitionProvider',atom.uri,storeAt);
        const stores=storage.map(h=>[path.basename((h.uri||h.targetUri).fsPath),
            (h.range||h.targetSelectionRange).start.line+1]).sort((a,b)=>a[1]-b[1]);
        result.checks.push({source:'atomic',line:2165,word:'store',targets:stores});
        assert.deepEqual(stores,[541,683,789,894,999].map(line=>['atomic',line]));
        const doc=await vscode.workspace.openTextDocument(vscode.Uri.file(path.join(sdk,'variant')));
        await vscode.window.showTextDocument(doc,{preview:true});
        for(let i=0;i<100 && active()?.document.languageId!=='cpp';i++) await wait(25);
        assert.equal(active().document.languageId,'cpp');
        const pos=new vscode.Position(490,active().document.lineAt(490).text.indexOf('_Tail')+1);
        const hits=await command('vscode.executeDefinitionProvider',doc.uri,pos);
        const targets=hits.map(h=>[path.basename((h.uri||h.targetUri).fsPath),
            (h.range||h.targetSelectionRange).start.line+1]).sort();
        result.checks.push({source:'variant',line:491,word:'_Tail',targets});
        assert.deepEqual(targets,[['variant',349],['variant',384]]);
    } catch (e) {
        result.error=String(e.stack);
        throw e;
    } finally {
        fs.writeFileSync(path.join(out,'stdlib.json'),JSON.stringify(result,null,2));
    }
};
