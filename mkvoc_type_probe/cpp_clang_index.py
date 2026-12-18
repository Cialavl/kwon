"""Read a local compiler index alongside Kwon's live source and IFC bindings."""
from bisect import bisect_left
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor,as_completed
import json
from pathlib import Path
from threading import Lock,Thread
from time import monotonic,sleep

from cpp_clang_build import (FORMAT,collect,contents,plan,project_root,signature,stamp,
                             storage,tool)
from cpp_symbols import position
from cpp_dependencies import worker_budget


def read(path):
    return json.loads(path.read_bytes())


class Table:
    """collect() sorts by path, line, column and name, using sorted path IDs."""
    def __init__(self,data):
        self.files = [Path(p) for p in data['inputs']]
        self.ids = {path:i for i,path in enumerate(self.files)}
        self.rows = data['rows']

    def lookup(self,path,line,col,name):
        if path not in self.ids:
            return
        key = [self.ids[path],line,col,name]
        i = bisect_left(self.rows,key)
        if i<len(self.rows) and self.rows[i][:4]==key:
            for t,l,c,result,rank in self.rows[i][4]:
                yield self.files[t],l,c,result,tuple(map(tuple,rank))


class Compilation:
    def __init__(self,db,units):
        self.db = db
        self.root = project_root(db)
        self.manifest = storage(db)/'manifest.json'
        self.generation = stamp(self.manifest)
        record = read(self.manifest)
        self.config = tuple(record['config'])
        if record['version']!=FORMAT or self.config!=stamp(db):
            raise ValueError('Compilation database changed')
        self.flags = plan(db)
        self.files = {Path(f):self.manifest.parent/name for f,name in record['units'].items()}
        self.clang = tool() if self.files else None
        self.inputs = {}
        self.source_units = defaultdict(set)
        self.lock = Lock()
        self.pending = False
        self.epoch = 0
        self.overlays = {}
        self.last_check = monotonic()
        self.versions = {}
        self.failed = set()
        self.blocked = set()
        self.changed_units = set()
        self.additional = {}
        self.rows = {}
        for file,cache in self.files.items():
            data = read(cache)
            if data['signature']!=signature(self.clang,self.flags[file]):
                raise ValueError('Compiler or options changed')
            self.track(file,data)
            self.rows[file] = Table(data)
        self.original_units = {p:set(group) for p,group in self.source_units.items()}
        for unit in units:
            path = Path(unit.path)
            if path in self.inputs:
                self.set_buffer(path,unit.tree.text)
        self.versions = {p:stamp(p) if p.is_file() else None for p in self.inputs}
        self.rebuild(self.invalid())

    def track(self,file,data):
        for name,(time,size,digest) in data['inputs'].items():
            path = Path(name)
            if not path.is_relative_to(self.root):
                raise ValueError('Invalid source path in index')
            self.source_units[path].add(file)
            self.inputs[path] = (time,size,digest)

    def set_buffer(self,path,text):
        if path not in self.inputs:
            return False
        data = text.encode('utf8') if text is not None else None
        if (data is not None and contents(data)==self.inputs[path][2] and
                path.is_file() and stamp(path)==self.inputs[path][:2]):
            data = None
        if self.overlays.get(path)==data:
            return False
        if data is None:
            self.overlays.pop(path,None)
        else:
            self.overlays[path] = data
        return True

    def invalid(self):
        affected = set()
        for path,(time,size,_) in self.inputs.items():
            try:
                if path not in self.overlays and (time,size)==stamp(path):
                    continue
            except OSError:
                pass
            affected.update(self.source_units[path])
        return affected

    def rebuild(self,affected):
        self.epoch += 1
        self.changed_units.update(affected)
        self.blocked = {p for p,files in self.source_units.items() if files & self.changed_units}
        if self.changed_units and not self.pending:
            self.pending = True
            Thread(target=self.refresh,daemon=True).start()

    def analyze(self,file,dirty,buffers):
        data = (collect(self.root,file,self.clang,self.flags[file],buffers)
                if dirty else read(self.files[file]))
        extra = {}
        for name,values in data['inputs'].items():
            path = Path(name)
            if file not in self.original_units.get(path,()):
                digest = contents(path.read_bytes()) if path in buffers else values[2]
                extra[path] = (*values[:2],digest)
        return Table(data),extra

    def refresh(self):
        # Discard superseded jobs. Never write an unsaved buffer to the disk index.
        while True:
            with self.lock:
                epoch = self.epoch
            sleep(0.35)
            with self.lock:
                if epoch!=self.epoch:
                    continue
                buffers = self.overlays.copy()
                changed = self.changed_units.copy()
                dirty = self.invalid() & changed
                updated = {}
                failed = self.failed - changed
            if changed:
                with ThreadPoolExecutor(max_workers=min(len(changed),worker_budget()),
                                        thread_name_prefix='kwon-refresh') as workers:
                    jobs = {workers.submit(self.analyze,f,f in dirty,buffers):f for f in sorted(changed)}
                    for job in as_completed(jobs):
                        if epoch!=self.epoch:
                            for pending in jobs:
                                pending.cancel()
                            break
                        try:
                            updated[jobs[job]] = job.result()
                        except (OSError,ValueError,IndexError,KeyError,TypeError):
                            failed.add(jobs[job])
            with self.lock:
                if epoch!=self.epoch:
                    continue
                for file in failed:
                    self.rows.pop(file,None)
                for file,(rows,extra) in updated.items():
                    self.rows[file] = rows
                    # Track overlay-only includes without removing static
                    # dependencies needed when the user closes the buffer.
                    for path in self.additional.pop(file,()):
                        self.source_units[path].discard(file)
                        if not self.source_units[path]:
                            self.source_units.pop(path)
                            self.inputs.pop(path,None)
                            self.versions.pop(path,None)
                    for path,values in extra.items():
                        self.source_units[path].add(file)
                        self.inputs.setdefault(path,values)
                        self.versions.setdefault(path,values[:2])
                    self.additional[file] = set(extra)
                self.changed_units.clear()
                self.blocked.clear()
                self.failed = failed
                self.pending = False
                return

    def changed(self,path,text):
        with self.lock:
            if self.set_buffer(path,text):
                self.rebuild(self.source_units[path])

    def lookup(self,u,offset,word):
        with self.lock:
            now = monotonic()
            if now-self.last_check>=0.5:
                self.last_check = now
                current = {p:stamp(p) if p.is_file() else None for p in self.versions}
                changed = {f for p,old in self.versions.items() if current[p]!=old for f in self.source_units[p]}
                self.versions = current
                if changed:
                    self.rebuild(changed)
            path = Path(u.path)
            if path in self.blocked:
                return None
            pos = position(u.tree,offset)
            hits = set()
            for file in self.source_units.get(path,()):
                if file in self.rows:
                    hits.update(self.rows[file].lookup(path,pos['line'],pos['character'],word))
            return hits


class CompilerIndex:
    """Only explicitly indexed compilation databases activate compiler analysis."""
    def __init__(self):
        self.projects = {}
        self.directories = {}

    def changed(self,path,text=None):
        for project in self.projects.values():
            if project:
                project.changed(Path(path),text)

    def reusable(self,path):
        for project in self.projects.values():
            if Path(path) in project.inputs and not project.overlays and not project.pending:
                try:
                    return stamp(project.db)==project.config and not project.invalid()
                except OSError:
                    return False
        return False

    def find(self,path):
        directory = path.parent
        now = monotonic()
        prior = self.directories.get(directory)
        if prior and prior[0]>now:
            return prior[1]
        config = None
        for parent in path.parents:
            if parent==parent.parent:
                break
            for db in (parent/'compile_commands.json',parent/'build/compile_commands.json'):
                if db.is_file() and (storage(db)/'manifest.json').is_file():
                    config = db
                    break
            if config:
                break
        self.directories[directory] = now+3,config
        return config

    def resolve(self,units,u,offset,word):
        if u.module or u.imports or not word.isidentifier():
            return None
        db = self.find(Path(u.path))
        if not db:
            return None
        try:
            project = self.projects.get(db)
            if not project or stamp(project.manifest)!=project.generation:
                project = Compilation(db,units)
                self.projects[db] = project
            if stamp(db)!=project.config:
                return None
            hits = project.lookup(u,offset,word)
        except (OSError,ValueError,KeyError,IndexError,TypeError):
            return None
        if not hits:
            return None
        locations = set()
        results = set()
        for file,line,col,ty,rank in hits:
            locations.add((file,line,col))
            if ty:
                results.add(ty)
        if len(locations)>1 and len(results)==1 and all(r for *_,r in hits):
            inputs = {tuple(arg for arg,_ in r) for *_,r in hits}
            exact = {(f,l,c) for f,l,c,_,r in hits if not any(cast for _,cast in r)}
            if len(inputs)==1 and len(exact)==1:
                locations = exact
        length = len(word.encode('utf-16-le'))//2
        links = [dict(path=str(file),range=dict(start=dict(line=l,character=c),
                                                end=dict(line=l,character=c+length)))
                 for file,l,c in sorted(locations)]
        return links,next(iter(results)) if len(results)==1 else None
