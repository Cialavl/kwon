"""Small, hand-anchored F12 sample. No builds or test executables."""
import argparse,csv,hashlib,re,time
from pathlib import Path
from dataclasses import replace
from collections import Counter
from opencv_inputs import OUT,SRC,save,inputs,source_dirs
from cpp_ast import Parser
from semantic_server import Project
from cpp_environment import environment
import cpp_workspace_cache as cache
import cpp_live_workspace as workspace

FOLDER='samples/cpp/tutorial_code/ImgProc/'
FILES=['Smoothing/Smoothing','Threshold','Morphology_1','Morphology_2','Pyramids/Pyramids',
       'BasicLinearTransforms','morph_lines_detection/Morphology_3',
       'changing_contrast_brightness_image/changing_contrast_brightness_image']
# OpenCV e4f78fbc. First usage in each sample. imread returns Mat in every chosen call.
ANCHORS={'Mat':('core',955),'imread':('imgcodecs',386),
         'namedWindow':('highgui',239),'imshow':('highgui',345),'waitKey':('highgui',291),
         'cvtColor':('imgproc',3608),'blur':('imgproc',1414),'medianBlur':('imgproc',1284),
         'GaussianBlur':('imgproc',1307),'bilateralFilter':('imgproc',1340)}

def position(lines,word,line):
    text=lines[line-1]
    c=re.search(r'\b'+word+r'\b',text).start()
    return len(text[:c].encode('utf-16-le'))//2

def probes(root,p,lines):
    for word in ('argc','argv'):
        decl,use,*_= [i for i,line in enumerate(lines,1) if re.search(r'\b'+word+r'\b',line.split('//')[0])]
        yield 'parameter',word,use,p,decl,position(lines,word,decl)
    for word,(mod,num) in ANCHORS.items():
        uses=[i for i,line in enumerate(lines,1) if re.search(r'\b'+word+r'\b',line.split('//')[0])]
        if not uses:continue
        header='core/mat' if mod=='core' else mod
        file=root/f'modules/{mod}/include/opencv2/{header}.hpp'
        col=position(file.read_text(encoding='utf-8-sig').splitlines(),word,num)
        yield 'type' if mod=='core' else 'function',word,uses[0],file,num,col
    for i,line in enumerate(lines,1):
        m=re.match(r'#include ["<]opencv2/(\w+).hpp[>"]',line)
        if m:
            word=m[1]
            file=root/f'modules/{word}/include/opencv2/{word}.hpp'
            if not file.is_file():raise FileNotFoundError(file)
            yield 'include',word,i,file,1,0

def run(mode):
    x=inputs(mode=='configured')
    root=SRC if mode=='configured' else Path(x['source'])
    hashes={r['path']:r['sha256'] for r in x['files']}
    cache.INDEX=OUT/mode/'navigation.sqlite3'
    if mode in ('source_dirs','source_flag'):
        # Explicit experiment only. Inject discovered folders at the normal
        # context boundary, without a compilation database. The flag variant isolates just one macro.
        dirs=source_dirs(root)
        def source_only(self,path,*args,**kwargs):
            env=environment(path)
            extra=('/DHAVE_OPENCV_IMGCODECS',) if mode=='source_flag' else ()
            return replace(env,includes=dirs,flags=env.flags+extra)
        workspace.SourceIndex.profile=source_only
    target=OUT/mode
    target.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter()
    counts={}
    details=[]
    with Parser() as parser,(target/'f12.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['file','line','column','kind','word','expected','target_line','target_column','status','hits','ms','conditions'])
        for name in FILES:
            p=root/(FOLDER+name+'.cpp')
            data=p.read_bytes()
            if hashlib.sha256(data).hexdigest()!=hashes[p.relative_to(root).as_posix()]:raise ValueError(p)
            text=data.decode('utf-8-sig')
            lines=text.splitlines()
            project=Project(parser,'')
            then=time.perf_counter()
            u=project.change(str(p),text,1)
            env=u.compile_profile or environment(p)
            if bool(env.build)!=(mode=='configured'):raise ValueError(env.build)
            if mode=='auto' and env.origin!='source':raise ValueError(env.origin)
            if mode in ('source_dirs','source_flag') and tuple(env.includes)!=dirs:raise ValueError(env)
            info=dict(file=name,open_ms=round((time.perf_counter()-then)*1000,2),diagnostics=len(u.tree.diagnostics),
                      include_dirs=len(env.includes),headers=len(u.tree.headers),language=env.language,results=Counter())
            details.append(info)
            print(name,'opened',info,flush=True)
            for kind,word,num,file,line,col in probes(root,p,lines):
                c=position(lines,word,num)
                before=time.perf_counter()
                hits=project.request(dict(op='definition',path=str(p),version=1,line=num-1,character=c+len(word)//2)) or []
                ms=round((time.perf_counter()-before)*1000,3)
                points=[(Path(h['path']),h['range']['start']['line']+1,h['range']['start']['character']+1) for h in hits]
                expected=(file,line,col+1)
                status=('exact' if points==[expected] else 'multiple' if expected in points else 'different' if points else 'missing')
                w.writerow([p.relative_to(root),num,c+1,kind,word,file.relative_to(root),line,col+1,status,
                            ' | '.join(f'{q}:{l}:{a}' for q,l,a in points),ms,'|'.join(h.get('kwonCondition','') for h in hits)])
                if any(h.get('kwonCondition') for h in hits):
                    info['conditional']=info.get('conditional',0)+1
                counts.setdefault(kind,Counter())[status]+=1
                info['results'][status]+=1
                f.flush()
            print(name,info['results'],flush=True)
    save(target/'f12.json',dict(mode=mode,snapshot=x['digest'],seconds=round(time.perf_counter()-start,2),
                                counts=counts,details=details))
    print(counts,flush=True)

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('mode',choices=['auto','default','source_dirs','source_flag','configured'])
    mode=cli.parse_args().mode
    # Retain the original unconfigured measurement in default/ for comparison.
    run('auto' if mode=='default' else mode)
