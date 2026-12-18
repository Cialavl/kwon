"""Independent SDK declaration and redeclaration inventory for reviewing F12 cases."""
from pathlib import Path
from collections import defaultdict,Counter
import json
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stl_reference import profile,source,kind,runtime,OUT,SPECIAL,physical,VC,save
from cpp_header_tokens import spelling

ROOT = OUT/'symbol-audit'
def run():
    _,ci,_=runtime()
    decl={k.value for k in ci.CursorKind.get_all_kinds() if k.is_declaration()}
    files={Path(f['path']) for f in json.loads((OUT/'manifest.json').read_bytes())['files']}
    byname=defaultdict(set)
    macros=defaultdict(set)
    diag={}
    for main in [None,*SPECIAL]:
        tu,errors=profile('#define _ENABLE_STL_INTERNAL_CHECK 1\n'+(source() if not main else '#include <'+main+'>\n'))
        if errors:
            diag[main or 'all']=errors
            print(str(main),errors[:2],flush=True)
        if errors and not main:raise ValueError(errors[:3])
        for d in tu.cursor.walk_preorder():
            if d._kind_id==ci.CursorKind.MACRO_DEFINITION.value:
                q=spelling(d.location)
                if q and q[0] in files:
                    macros[d.spelling].add((q[0].name,*q[1:]))
                continue
            if d._kind_id not in decl or not d.spelling or not d.location.file:continue
            w=d.spelling
            if not w.isidentifier():continue
            pt=physical(d,w)
            if not pt or pt[0] not in files:continue
            p,l,c=pt
            if main and p.name!=main:continue
            parent=d.semantic_parent
            owner=parent.spelling if parent and parent.kind!=ci.CursorKind.TRANSLATION_UNIT else ''
            usr=d.get_usr()
            byname[w].add((p.name,l+1,c+1,kind(d),owner,usr,int(d.is_definition())))
        print(main,len(byname),sum(map(len,byname.values())),flush=True)
    ROOT.mkdir(exist_ok=True)
    save(ROOT/'diag.json',diag)
    for name,records in [('decl',byname),('macro',macros)]:
        (ROOT/(name+'.json')).write_text(json.dumps({k:sorted(v) for k,v in records.items()}),encoding='utf8')

if __name__=='__main__':run()
