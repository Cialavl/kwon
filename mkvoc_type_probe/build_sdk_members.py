"""Extract declaration families for source navigation in dependent SDK code."""
from collections import defaultdict
import json
from pathlib import Path

from build_std_headers import FOLDER,HEADER,MANIFEST,PCH
from cpp_clang_api import runtime
from cpp_sdk_types import physical,token

INDEX = FOLDER/'members.json'
RECORD = {'CLASS_DECL','STRUCT_DECL','CLASS_TEMPLATE','CLASS_TEMPLATE_PARTIAL_SPECIALIZATION','UNION_DECL'}
SCOPE = {'LINKAGE_SPEC','UNEXPOSED_DECL','NAMESPACE'}
MEMBER = {'CXX_METHOD','FUNCTION_TEMPLATE','FUNCTION_DECL','FIELD_DECL','TYPE_ALIAS_DECL',
          'VAR_DECL','TYPEDEF_DECL','ENUM_DECL','CONCEPT_DECL','UNEXPOSED_DECL','TYPE_ALIAS_TEMPLATE_DECL'}

def generate():
    rev=PCH.stat().st_mtime_ns
    inputs=json.loads(MANIFEST.read_bytes())
    if INDEX.is_file() and INDEX.stat().st_mtime_ns>max(rev,Path(__file__).stat().st_mtime_ns) and json.loads(INDEX.read_bytes())['pch']==rev:
        return
    files={Path(p):n for n,p in enumerate(inputs['inputs'])}
    _,ci,index=runtime()
    tu=index.parse(str(HEADER),args=[*inputs['args'],'-D_ENABLE_STL_INTERNAL_CHECK=1'],options=1)
    errors=[str(d) for d in tu.diagnostics if d.severity>=ci.Diagnostic.Error]
    if errors: raise RuntimeError(errors[:3])
    records=defaultdict(set)
    scopes=defaultdict(set)
    def visit(parent,chain):
        for d in parent.get_children():
            try:
                k=d.kind.name
            except ValueError:
                continue
            name=d.spelling
            if k in RECORD|MEMBER and name.isidentifier():
                p=physical(d.location,name)
                if p and p[0] in files:
                    loc=(files[p[0]],p[1]+1,token(*p)[1])
                    args=()
                    if k in ('CXX_METHOD','FUNCTION_DECL','FUNCTION_TEMPLATE'):
                        params=[c for c in d.get_children() if c.kind.name=='PARM_DECL']
                        if not any('...' in a.type.spelling for a in params) and '...' not in d.displayname:
                            minimum=len(params)
                            for a in reversed(params):
                                if not any(t.spelling=='=' for t in a.get_tokens()):break
                                minimum-=1
                            args=(minimum,len(params),int(k=='CXX_METHOD' and d.is_const_method()))
                    records[name].add((*loc,chain,k,args))
                    if k in RECORD and d.is_definition() and d.extent.end.file and Path(str(d.extent.end.file))==p[0]:
                        scopes[loc[0]].add((loc[1],d.extent.end.line,chain+(name,)))
            if k in SCOPE|RECORD|{'TYPE_ALIAS_TEMPLATE_DECL'} and (k not in RECORD or d.is_definition()):
                visit(d,chain+(name,) if name and k not in ('UNEXPOSED_DECL','LINKAGE_SPEC') else chain)
    visit(tu.cursor,())
    if rev!=PCH.stat().st_mtime_ns or any(Path(p).stat().st_mtime_ns!=s for p,s in inputs['inputs'].items()):
        raise ValueError('SDK inputs changed')
    result=dict(pch=rev,files=list(map(str,files)),records={k:sorted(v) for k,v in records.items()},
                scopes={n:sorted(v) for n,v in scopes.items()})
    tmp=INDEX.with_suffix('.tmp')
    tmp.write_text(json.dumps(result),encoding='utf8')
    tmp.replace(INDEX)
    print('Member families',len(records))

if __name__=='__main__':generate()
