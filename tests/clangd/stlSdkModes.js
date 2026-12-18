'use strict';
// Definition requests for physical MSVC SDK tokens. Check true absences
// independently of the historical scorer, which also counts empty controls.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {adapter,base,exe} = require('./dev');
const {Clangd,key} = require(path.join(adapter,'clangd'));
const read = f => fs.readFileSync(f,'utf8').replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
const manifest = JSON.parse(read('build/mkvoc_type_probe/stdlib-f12/native/manifest.json'));
const files = new Map(manifest.files.map(f => [path.basename(f.path),f.path]));
const table = path.resolve(path.dirname(exe),'../lib/clang/23/share/clang/Basic/Builtins.td');
assert.equal(read(table),read('third_party/llvm-project/clang/include/clang/Basic/Builtins.td'));
const root = fs.mkdtempSync(path.join(base,'dev-sdk-modes-'));
const main = path.join(root,'main.cpp');
const cl = path.resolve(manifest.vc,'../bin/Hostx64/x64/cl.exe');
const commands = [{file:main,directory:root,arguments:[
    cl,'/nologo','/TP','/std:c++23','/MT','/EHsc','/utf-8','/permissive-','/c',main]}];
fs.writeFileSync(main,'#include <vector>\n#include <iterator>\n#include <tchar.h>\n#include <conio.h>\n');
const log = fs.createWriteStream(path.join(root,'clangd.log'));
let published;
const navigationData = new Promise(resolve => { published = resolve; });
let pendingLog = '';
const client = new Clangd(exe,{root,directory:root,commands},chunk=>{
    log.write(chunk);
    pendingLog += chunk;
    if (pendingLog.includes('Published standard library navigation data')) published();
    pendingLog = pendingLog.slice(-64);
});
const docs = new Map();
const checks = [];
async function query(name,line,column,word) {
    const file = files.get(name);
    if (!docs.has(file)) {
        const text = read(file);
        docs.set(file,text.split('\n'));
        client.update(file,1,text,false);
    }
    const character = column-1;
    assert.equal(docs.get(file)[line-1].slice(character,character+word.length),word);
    const hits = await client.query('definition',file,1,{line:line-1,character});
    const targets = hits.map(({path:target,range:{start:s,end:e}}) => {
        assert.equal(s.line,e.line);
        const row = read(target).split('\n')[s.line];
        assert.equal(row.slice(s.character,e.character),word);
        assert.ok(key(file)!==key(target) || s.line!==line-1 || s.character!==character);
        return {target,line:s.line+1,row};
    });
    checks.push({name,line,column,word,targets});
    return targets;
}
async function run() {
    console.log(root);
    try {
        await client.ready;
        await client.request('sync',null);
        const friends = await query('xutility',2063,9,'_Verify_range');
        for (const [file,line] of [['iterator',1424],['vector',208],['xutility',1537]])
            assert.ok(friends.some(t=>key(t.target)===key(files.get(file)) && t.line===line),file);
        for (const [line,col,word] of [[2927,31,'__AuToQuOtE'],[2927,43,'__In_impl_'],
                                       [2957,35,'__In_impl_'],[2958,35,'__In_impl_']]) {
            const hits = await query('sal.h',line,col,word);
            assert.ok(hits.length && hits.every(t=>key(t.target)===key(files.get('sal.h')) &&
                t.row.trimStart().startsWith('#define '+word+' ')));
        }
        for (const [name,line,col,word] of [['new',34,12,'__builtin_launder'],
                                             ['vcruntime_typeinfo.h',93,13,'__builtin_is_constant_evaluated']]) {
            const hits = await query(name,line,col,word);
            assert.equal(hits.length,1);
            assert.equal(key(hits[0].target),key(table));
            assert.ok(hits[0].row.includes('let Spellings = ["'+word+'"]'));
        }
        // Wait for the data used by navigation, not just the earlier indexing log.
        await Promise.race([navigationData, new Promise((_, reject) => {
            setTimeout(() => reject(Error('No standard library navigation data')), 45000).unref();
        })]);
        for (const [file,line,col,word,header,definition] of [
            ['algorithm',666,26,'move','type_traits',1634],
            ['algorithm',949,36,'forward','type_traits',1623],
            ['xutility',5485,17,'move','xutility',5468],
            ['regex',1681,18,'_Destroy_range','xmemory',1102],
            ['regex',2318,40,'length','regex',323],
            ['mdspan',354,33,'rank','mdspan',180],
            ['format',603,99,'iterator','__msvc_ranges_tuple_formatter.hpp',697],
            ['ranges',4689,72,'extent','span',297],
            ['xstring',928,41,'_Is_elem_cvptr','xstring',659],
            ['xnode_handle.h',205,29,'_Ptr','xnode_handle.h',202],
            ['flat_map',367,35,'extract','flat_map',689],
            ['flat_set',115,35,'extract','flat_set',405],
            ['execution',728,50,'load','atomic',1014],
            ['atomic',1238,39,'load','atomic',1128],
            ['memory',4410,73,'forward','type_traits',1623],
            ['__msvc_ranges_to.hpp',1131,49,'forward','type_traits',1623],
            ['ranges',9257,39,'views','__msvc_ranges_to.hpp',592],
            ['vector',3665,28,'parse','format',2899],
            ['vector',3670,28,'format','format',2913],
            ['__msvc_ranges_tuple_formatter.hpp',1062,34,'parse','format',2899],
            ['__msvc_ranges_tuple_formatter.hpp',1083,32,'format','format',2913],
            ['__msvc_ranges_tuple_formatter.hpp',1116,28,'parse','__msvc_ranges_tuple_formatter.hpp',984],
            ['format',1473,19,'_On_hash','format',1248],
            ['format',2839,26,'_Unwrapped','__msvc_string_view.hpp',1439],
            ['flat_map',699,21,'_Is_sorted_maybe_unique','flat_map',986],
            ['flat_set',413,21,'_Is_sorted_maybe_unique','flat_set',544],
            ['ppltasks.h',6604,173,'_IsCanceled','pplcancellation_token.h',368],
            ['vcruntime_string.h',36,32,'memcpy_s','corecrt_memcpy_s.h',40],
            ['vcruntime_string.h',51,32,'memmove_s','corecrt_memcpy_s.h',69],
        ]) {
            const hits = await query(file,line,col,word);
            assert.deepEqual(hits.map(h => [key(h.target),h.line]),
                [[key(files.get(header)),definition]], file+' '+line+' '+word);
        }
        // Clang instantiations of the smart-pointer constructors/assignments,
        // tuple assignments and pair constructors/assignments/get select the
        // lvalue overload, including when the enclosing parameter is T&&.
        for (const [file,sites] of [
            ['memory',[[1706,76],[3420,53],[3428,53],[3442,37],[3449,37],
                [3561,53],[3584,53],[3589,37]]],
            ['tuple',[[706,30],[707,30],[718,30],[719,30],[750,30],[751,30],
                [760,30],[761,30],[789,42],[790,42],[799,42],[800,42]]],
            ['utility',[[329,22],[329,67],[344,22],[344,73],[410,23],[411,23],
                [422,23],[423,23],[459,23],[460,23],[471,23],[472,23],
                [773,21],[775,21],[782,17],[788,17],[795,21],[797,21],[804,17],[810,17]]],
        ]) {
            for (const [line,column] of sites) {
                const hits = await query(file,line,column,'forward');
                assert.deepEqual(hits.map(h=>[key(h.target),h.line]),
                    [[key(files.get('type_traits')),1623]],file+' '+line+' '+column);
            }
        }
        // Compare the participating overloads, not the size or order of the
        // result set. A dependent expression may have several valid owners.
        for (const [file,line,col,word,header,keep,exclude] of [
            ['random',53,75,'result_type','random',[443,836],[4712]],
            ['random',285,41,'min','random',[4718],[]],
            ['flat_map',321,68,'value_type','vector',[474],[2928]],
            ['flat_map',324,74,'value_type','vector',[474],[2928]],
            ['xmemory',932,46,'value_type','vector',[474,2928],[]],
            ['xutility',2901,90,'_Unwrapped','xutility',[2073,2078,4637,4642],[]],
            ['xutility',2909,20,'_Seek_to','iterator',[1469],[1462]],
            ['xutility',4651,18,'_Seek_to','iterator',[1462],[1469]],
            ['xutility',7023,18,'_Seek_to','xutility',[2086,4654],[4650]],
            ['iterator',1463,18,'_Seek_to','xutility',[2086,4650],[4654]],
            ['iterator',1470,18,'_Seek_to','xutility',[2086,4654],[4650]],
            ['__msvc_ranges_to.hpp',1093,82,'end','vector',[1857,3126],[1862,3130]],
            ['__msvc_ranges_to.hpp',1096,80,'end','xstring',[2098],[2104]],
            // Mutable iterators declare aliases but inherit _Seek_to.
            ['__msvc_iter_core.hpp',71,65,'iterator_concept','vector',[34,261],[]],
            ['__msvc_iter_core.hpp',74,66,'iterator_category','forward_list',[121,192],[]],
            ['__msvc_iter_core.hpp',77,59,'value_type','deque',[439],[]],
            ['__msvc_iter_core.hpp',83,64,'difference_type','list',[231],[]],
            ['__msvc_iter_core.hpp',86,56,'pointer','xtree',[279],[]],
            ['__msvc_iter_core.hpp',89,58,'reference','xstring',[276],[]],
            ['__msvc_iter_core.hpp',31,44,'allocator_type','map',[87],[]],
            ['__msvc_iter_core.hpp',31,44,'allocator_type','unordered_set',[77],[]],
            ['__msvc_iter_core.hpp',80,61,'element_type','span',[282],[]],
            ['xutility',707,43,'element_type','span',[282],[]],
            ['xutility',2754,40,'begin','ranges',[559,607,610],[]],
            ['xutility',2823,40,'end','xtree',[1161,1166],[]],
            ['xutility',3379,40,'size','ranges',[571,625],[]],
            ['xutility',2973,19,'_Unchecked_begin','xhash',[729,733],[]],
            ['xutility',2988,62,'_Unchecked_begin','span',[534],[]],
            ['xutility',3026,19,'_Unchecked_end','forward_list',[833],[]],
            ['xutility',3040,72,'_Unchecked_end','__msvc_string_view.hpp',[1595],[]],
            // /MT selects iterator debug level 0. Inactive alternatives must
            // not become targets just because their tokens exist on disk.
            ['xutility',2901,90,'_Unwrapped','array',[114,383],[224]],
            ['xutility',2909,20,'_Seek_to','array',[120],[238]],
            ['xutility',4619,9,'_Verify_range','vector',[],[208,2700]],
            ['ranges',1906,57,'_Unwrapped','iterator',[1444],[215,221]],
            ['ranges',2212,66,'_Unwrapped','iterator',[1451],[215,221]],
        ]) {
            const hits = await query(file,line,col,word);
            const rows = hits.filter(t=>key(t.target)===key(files.get(header))).map(t=>t.line);
            assert.ok(keep.every(n=>rows.includes(n)) && exclude.every(n=>!rows.includes(n)),
                file+' '+line+' '+word+' -> '+header+' '+rows);
        }
        const emplace = await query('__msvc_ranges_to.hpp',1135,45,'end');
        assert.ok(emplace.some(t=>key(t.target)===key(files.get('list'))));
        assert.ok(emplace.every(t=>!['array','span','xstring','__msvc_string_view.hpp']
            .some(name=>key(t.target)===key(files.get(name)))));
        for (const [file,line,col,word,expected] of [
            ['xmemory',2417,34,'begin',['deque:902','vector:1847','vector:3118','xstring:2090']],
            ['xmemory',2429,34,'end',['xhash:721','xtree:1161']],
            ['execution',1769,44,'load',['atomic:548','atomic:698','atomic:804','atomic:909','atomic:1014']],
            ['chrono',4130,50,'is',['xlocale:2427','xlocale:2660','xlocale:2851','xlocale:3052']],
            ['xmemory',632,17,'destroy',['scoped_allocator:253','xpolymorphic_allocator.h:307']],
            ['__msvc_ranges_to.hpp',1122,27,'reserve',['vector:1730','vector:3110','xstring:2373']],
            ['iterator',460,63,'eof',['__msvc_string_view.hpp:354','__msvc_string_view.hpp:472',
                '__msvc_string_view.hpp:622']],
        ]) {
            const hits = await query(file,line,col,word);
            assert.deepEqual(hits.map(t=>path.basename(t.target)+':'+t.line).sort(),expected.sort(),word);
        }
        const flags = await query('safeint.h',418,51,'isInt');
        assert.ok(flags.length && flags.every(t => /isInt\s*=\s*true/.test(t.row)));
        for (const [line,col,word,forwarders] of [
            [2069,17,'_Verify_offset',[2067]],
            [2080,88,'_Unwrapped',[2073,2078]],
            [4619,9,'_Verify_range',[4618,4624]],
        ]) {
            const hits = await query('xutility',line,col,word);
            if (line===2080) {
                assert.ok(hits.some(t=>key(t.target)===key(files.get('iterator')) && t.line===1451));
                assert.ok(hits.every(t=>key(t.target)!==key(files.get('forward_list')) &&
                    key(t.target)!==key(files.get('filesystem')) &&
                    !(key(t.target)===key(files.get('iterator')) && t.line===1444)));
            }
            assert.ok(hits.length && hits.every(t => key(t.target)!==key(files.get('xutility')) ||
                !forwarders.includes(t.line)), 'recursive candidate for '+word);
        }
        for (const item of JSON.parse(read('mkvoc_type_probe/stl_absent_cases.json'))) {
            if (item.kind==='absent')
                assert.deepEqual(await query(...item.source),item.expected,item.evidence);
        }
    } finally {
        client.dispose();
        await client.exited;
        log.end();
        fs.writeFileSync(path.join(root,'checks.json'),JSON.stringify(checks,null,2));
    }
    console.log('PASS SDK definitions and absence controls',checks.length);
}
run().catch(e=>{console.error(e);process.exitCode=1;});
