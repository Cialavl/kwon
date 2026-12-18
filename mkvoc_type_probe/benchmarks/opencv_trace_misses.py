from opencv_built import *
from cpp_build_activity import command_context
from cpp_header_index import compiler_args,annotate
from cpp_clang_api import runtime
from collections import defaultdict
import csv

def main():
    db=connect()
    commands=json.loads(COMMANDS.read_bytes())
    files=defaultdict(list)
    with (HOME/'kwon092final-pending.csv').open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if r['status'] in ('missing','different'):files[r['path']].append(r)
    _,ci,index=runtime()
    for name,points in files.items():
        path=SRC/name
        owner=SRC/points[0]['owner']
        row=next(r for r in commands if Path(r['directory'])/r['file']==owner)
        text=path.read_text(encoding='utf-8-sig')
        args=compiler_args(owner,command_context(row,COMMANDS))
        tu=index.parse(str(owner),args=args,unsaved_files=[(str(path),text)],options=513)
        f=tu.get_file(str(path))
        extent=ci.SourceRange.from_locations(ci.SourceLocation.from_offset(tu,f,0),ci.SourceLocation.from_offset(tu,f,len(text.encode())))
        coords={(int(r['line']),int(r['col'])) for r in points}
        def detail(cur):
            ref=cur.referenced
            if not ref:return [cur._kind_id,None]
            return [cur._kind_id,ref._kind_id,ref.spelling,ref.location.line,ref.location.column]
        for tok,cur in annotate(tu,ci,extent):
            location=tok.location
            if (location.line,location.column) not in coords:continue
            selected=ci.Cursor.from_location(tu,ci.SourceLocation.from_position(tu,f,location.line,location.column))
            print(path.name,location.line,location.column,tok.spelling,detail(cur),detail(selected),flush=True)
if __name__=='__main__':main()
