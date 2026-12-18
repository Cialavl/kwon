"""Conditional structure and active directive metadata for the traced pass."""
from bisect import bisect_right
from cpp23_tokens import tokenize


class Directives:
    def __init__(self,source,preamble):
        self.prefix = '__kwon_source_region_'
        while self.prefix in source or self.prefix in preamble:
            self.prefix += '_'
        self.stack = []
        self.events = []
        self.current = {}
        self.line_offset = 0
        self.filename = None

    def conditional(self,name,offset):
        if name in ('if','ifdef','ifndef'):
            self.stack.append(False)
        elif name in ('elif','elifdef','elifndef','else','endif'):
            if not self.stack or (self.stack[-1] and name!='endif'):
                raise ValueError(f'unexpected #{name} at offset {offset}')
            if name=='endif':
                self.stack.pop()
            elif name=='else':
                self.stack[-1] = True

    def event(self,kind,data):
        self.events.append((kind,data))
        return self.prefix+'event'+str(len(self.events)-1)

    def directive(self,part,text):
        """Only the second stream contains markers. Inactive #if branches
        drop the markers along with the definitions they refer to."""
        name = part[1].value if len(part)>1 else ''
        self.conditional(name,part[0].start)
        if name=='line':
            if len(part)<3:
                raise ValueError('empty #line')
            header = self.event(name,part[-1].end)
            return '',header+' '+text[part[2].start:part[-1].end]+' '+self.prefix+'end'
        if name=='error':
            return '',self.event('error',part[0].start)
        return None

    def definition(self,line):
        tokens = tokenize(line,True,header_names=False)
        if len(tokens)<3 or tokens[0].value!='#' or tokens[1].value not in ('define','undef'):
            return line
        name = tokens[2].value
        arity = None
        if len(tokens)>3 and tokens[3].value=='(' and tokens[3].start==tokens[2].end:
            end = next((i for i,t in enumerate(tokens[4:],4) if t.value==')'),None)
            if end is not None:
                params = [t.value for t in tokens[4:end]]
                arity = sum(s not in (',','...') for s in params),'...' in params
        stamp = self.event('signature',(name,arity))
        for t in reversed(tokens[3:]):
            if t.value in ('__LINE__','__FILE__'):
                line = line[:t.start]+self.prefix+t.value+line[t.end:]
        return line+'\n'+stamp

    def apply(self,id,items,starts):
        kind,data = self.events[id]
        if kind=='error':
            raise ValueError(f'active #error at offset {data}')
        if kind=='signature':
            name,arity = data
            self.current[name] = arity
        if kind=='line':
            args = []
            for t in items:
                if t.value==self.prefix+'end':
                    break
                args.append(t)
            if not (1<=len(args)<=2 and args[0].value.isdecimal()
                    and 0<int(args[0].value)<=2147483647):
                raise ValueError('invalid #line number')
            self.line_offset = int(args[0].value)-bisect_right(starts,data)-1
            if len(args)==2:
                if args[1].category!='quoted' or not args[1].value.startswith('"'):
                    raise ValueError('invalid #line file name')
                self.filename = args[1].value

    def check_arity(self,region):
        arity = self.current.get(region.macro)
        if not arity or len(region.tokens)<2 or region.tokens[1].value!='(':
            return
        required,variadic = arity
        depth = commas = 0
        for i,t in enumerate(region.tokens[1:],1):
            depth += (t.value=='(')-(t.value==')')
            if depth==1 and t.value==',':
                commas += 1
            if not depth:
                count = 0 if i==2 and not required else commas+1
                if count<required or (not variadic and count!=required):
                    raise ValueError(f'wrong arity for {region.macro} at offset {region.begin}')
                return
        raise ValueError(f'unterminated call to {region.macro}')

    def match(self,regions,starts,tokens,traced):
        selected = []
        edits = []
        index = -1
        items = iter(traced)
        for t in items:
            label = t.value[len(self.prefix):] if t.value.startswith(self.prefix) else ''
            if label.startswith('event') and label[5:].isdigit():
                self.apply(int(label[5:]),items,starts)
                continue
            if label.isdigit():
                index = int(label)
                if index>=len(regions):
                    raise ValueError('unknown macro region')
                self.check_arity(regions[index])
                continue
            if index<0 or len(selected)>=len(tokens):
                raise ValueError('unexpected token in traced stream')
            section = regions[index]
            plain = tokens[len(selected)]
            builtin = label or section.macro
            if builtin=='__LINE__' and plain.category=='number':
                edits.append((plain,str(bisect_right(starts,section.begin)+self.line_offset)))
            elif builtin=='__FILE__' and plain.category=='quoted':
                if self.filename is not None:
                    edits.append((plain,self.filename))
            elif plain.value!=t.value:
                raise ValueError('macro tracing changed the token stream')
            selected.append(index)
        if len(selected)!=len(tokens):
            raise ValueError('incomplete macro trace')
        return selected,edits
