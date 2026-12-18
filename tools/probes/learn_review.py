"""Independent declaration checks for the 48-lesson fixture.

Keep reviewed SDK signatures separate from the editor's lookup. The local
rules describe the lesson snippets only. Neither path reads observed targets.
"""
from functools import lru_cache
from pathlib import Path
import re

from stl_reference import VC
from stl_history import normal


# (physical module/header, source line, signature fragment).
MEMBERS = {
    'inputText': ('builder.cppm',102,'auto inputText(IdTag<Id>)'),
    'bind': ('builder.cppm',205,'auto bind(IdTag<Key>, R&... args)'),
    'connect': ('builder.cppm',433,'auto connect(Args&... args)'),
    'page': ('builder.cppm',498,'auto page(IdTag<Key>, std::string title'),
    'pages': ('builder.cppm',540,'auto pages(P... p)'),
    'pageBook': ('builder.cppm',546,'auto pageBook(IdTag<Key>)'),
    'view.root': ('window.cppm',486,'decltype(auto) root() const'),
    'find': ('window.cppm',496,'decltype(auto) find(wg2::IdTag<Id>)'),
    'view.show': ('window.cppm',508,'void show() const { checked().show(); }'),
    'hide': ('window.cppm',509,'void hide() const { checked().hide(); }'),
    'onCloseRequest': ('window.cppm',526,'void onCloseRequest('),
    'CloseAction': ('window.cppm',120,'enum class CloseAction'),
    'Hide': ('window.cppm',120,'Close, Hide, Reject'),
    'Sender': ('engine.cppm',158,'class Sender'),
    'post': ('engine.cppm',161,'bool post(Message value)'),
    'ref.show': ('engine.cppm',186,'void show() const { if (auto* w'),
    'weak': ('engine.cppm',245,'WindowRef<Screen> weak() const'),
    'endpoint': ('engine.cppm',258,'Sender<M> endpoint() const'),
    'window.root': ('engine.cppm',261,'decltype(auto) root() const'),
    'engine.Mk': ('engine.cppm',10,'export namespace Mk {'),
    'window.Mk': ('window.cppm',12,'export namespace Mk {'),
    'int.to_string': ('string',464,'to_string(int _Val)'),
    'types.Mk': ('types.cppm',10,'export namespace Mk {'),
    'Embedded': ('types.cppm',31,'struct Embedded {'),
    'right': ('types.cppm',44,'static Embedded right(float w)'),
    'Floating': ('types.cppm',53,'struct Floating {'),
    'size': ('types.cppm',56,'Floating& size(int w, int h)'),
    'center': ('types.cppm',57,'Floating& center()'),
    'single.resource': ('types.cppm',788,'R* resource() const'),
    'multi.resource': ('types.cppm',806,'T* resource() const'),
    'invalidate': ('types.cppm',789,'void invalidate(this auto& self)'),
    'rebind': ('types.cppm',793,'void rebind(this auto& self, T& value)'),
    'text': ('controls_atoms.cppm',18,'Dirty::Measure> text;'),
    'label': ('controls_atoms.cppm',86,'Dirty::Measure> label;'),
    'onClick': ('controls_atoms.cppm',87,'ButtonAction, Click> onClick{}'),
    'enabled': ('controls_atoms.cppm',121,'EnabledFlag enabled;'),
    'value': ('controls_display.cppm',48,'Dirty::Paint> value;'),
    'fixed.onChange': ('controls_input.cppm',83,'void(const std::string&)> onChange;'),
    'string.onChange': ('controls_input.cppm',129,'void(const std::string&)> onChange;'),
    'jthread': ('thread',346,'class jthread'),
    'this_thread': ('thread',200,'namespace this_thread'),
    'chrono': ('chrono',6274,'namespace chrono'),
    'stop_token': ('stop_token',118,'class stop_token'),
    'stop_requested': ('stop_token',155,'bool stop_requested() const'),
    'long.to_string': ('string',480,'to_string(long long _Val)'),
    'max': ('limits',647,'long long(max)()'),
    'min': ('limits',643,'long long(min)()'),
}


@lru_cache(maxsize=160)
def contents(file):
    return file.read_text(encoding='utf-8-sig')


def point(file,text,at):
    start = text.rfind('\n',0,at)+1
    return normal(str(file)),text.count('\n',0,at)+1,len(text[start:at].encode('utf-16-le'))//2+1


@lru_cache(maxsize=4)
def sdk_points(src):
    result = {}
    for name,(f,n,needle) in MEMBERS.items():
        file = (src if f.endswith('.cppm') else VC)/f
        line = contents(file).splitlines()[n-1]
        word = name.split('.')[-1]
        col = line.index(needle)+needle.index(word)
        result[name] = normal(str(file)),n,point(file,line,col)[2]
    return result


def local(file,word,pattern):
    text = contents(file)
    matches = list(re.finditer(pattern.replace('@',r'\b('+word+r')\b'),text,re.M))
    if len(matches)!=1:
        raise ValueError(f'Expected unique {word} in {file} for {pattern}')
    return point(file,text,matches[0].start(1))


def additional(src,file,t,at,w,role):
    sdk = sdk_points(src)
    left = t[:at].rstrip()
    right = t[at+len(w):].lstrip()
    number = next(int(d.name[6:8]) for d in file.parents if re.match(r'lesson\d\d_',d.name))
    if number>=48:
        # The checks below are specific to the original, independently reviewed lessons.
        return None
    if w=='Mk':
        if right.startswith(('::Floating','::Embedded')):
            return [sdk['types.Mk']]
        if right.startswith('::CloseAction'):
            return [sdk['window.Mk']]
        if right.startswith('::Sender'):
            return [sdk['engine.Mk']]
    if w=='to_string' and right.startswith('(++number)') and 'resource<int>()' in t:
        return [sdk['int.to_string']]
    if w=='to_string' and right.startswith('(model.value)'):
        return [sdk['long.to_string']]
    if w=='show' and left.endswith(('peer.','window.')):
        return [sdk['ref.show' if left.endswith('peer.') else 'view.show']]
    if w=='root':
        return [sdk['view.root' if left.endswith('window.') else 'window.root']]
    if w=='onChange':
        return [sdk['fixed.onChange' if 'inputText<64>' in t else 'string.onChange']]
    if w=='resource':
        return [sdk['multi.resource' if right.startswith('<') else 'single.resource']]
    if w in ('text','value','label') and left.endswith(('.root().','_id].','_id).')):
        return [sdk[w]]
    if w=='right' and left.endswith('Embedded::') or w=='connect' and left.endswith('.'):
        return [sdk[w]]
    if w in sdk and w not in ('text','value','label','right','connect'):
        return [sdk[w]]

    if number==32 and w=='start':
        return [local(file,w,r'struct '+name+r' \{ std::string @\(')
                for name in ('Training','Inference','Download')]
    if file.name=='task_panel.cppm' and left.endswith('job.'):
        decl = 'TaskState @;' if w=='state' else r'void @\('
        return [local(file.with_name(name+'_job.cppm'),w,decl)
                for name in ('training','inference','download')]
    if number==47 and left.endswith('state.'):
        return [local(file.with_name('task_state.cppm'),w,r'^\s*(?:std::string|float|bool|void) @')]
    if file.name=='counter_panel.cppm' and left.endswith('model.'):
        return [local(file.with_name('counter_model.cppm'),w,r'^\s*(?:std::int64_t|void) @')]
    if role=='function':
        return [local(file,w,r'^void \w+::@\(')]
    if w in ('refresh','start','add','sub','reset','update','increase','actions'):
        return [local(file,w,r'^\s*(?:void|auto) @\(')]
    if w=='layout':
        return [local(file,w,r'namespace \w+ \{\s+auto @\(')]
    if w in ('peer','send'):
        return [local(file,w,r'\[@\s*=')]
    if w=='buttons':
        decls = [m for m in re.finditer(r'auto& (buttons) =',t) if m.start(1)<at]
        return [point(file,t,decls[-1].start(1))]
    if w=='text':
        if left.endswith('message.'):
            return [local(file,w,r'std::string @;')]
        return [local(file,w,r'Text @\)' if right.startswith('.value') else r'const std::string& @\)')]
    if (w in ('model','job','state') and file.stem.endswith('panel')) or (w=='job' and number==32):
        method = 'refresh' if '::refresh(' in left else 'connect'
        return [local(file,w,r'::'+method+r'\((?:const )?auto& @\)')]
    if w=='window' and number==45:
        owner = 'Training' if 'struct Training {' in left else 'App'
        return [local(file,w,'Mk::View<'+owner+'> @;')]
    if w=='title':
        return [local(file,w,r'(?:const std::string&|std::string) @')]
    if w in ('ui','window','left','right','inspector','editor','preview','tools','counter','openTraining',
             'training','inference','download','job','result','status','progress','first','second','go','value',
             'number','prefix','count','i','stop','model','message','state','currentEpoch','epochs','epoch',
             'modelPath','inputFile','total','completed','filename','sizeMB','totalMB','downloadedMB','learningRate','running'):
        return [local(file,w,r'\b(?:Mk::(?:Window|View|Sender)<\w+>|CounterWindow|Training|Inference|Download|'
                      r'(?:Training|Inference|Download)?Job&?|TaskState|CounterModel|SetStatus|'
                      r'std::(?:string|stop_token|int64_t)|int\*?|float|bool|auto&) @')]
    return []
