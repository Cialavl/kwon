"""Subset of MKUI's lookup semantics on top of decoded IFC types. No OBJ or source input."""
import json
import re
from collections import Counter
from dataclasses import dataclass, field

from ifc_types import Type, indices

MAIN = 'voc.gui.main_window'
LAYOUT = 'voc.gui.main_layout'
SETTINGS = 'voc.gui.pages.system.settings.page'
COMPONENTS = 'voc.gui.components'
WORKFLOWS = 'voc.workflows'
BOXES = {'Mk::wg2::' + name + 'Storage' for name in (
    'BasicVBox', 'BasicHBox', 'BasicOverlay', 'BasicSubWindow', 'BasicTab', 'BasicTabBar')}
WRAPPERS = {'Mk::ui::detail::LayoutView', 'Mk::ui::Part', 'Mk::ui::detail::Storage',
            'Mk::ui::BoxSpec', 'Mk::ui::CardSpec'}
COMPONENT = 'Mk::wg2::detail::ComponentStorage'
STEP = re.compile(r'\s*\[\s*"([^"\\]+)"_id\s*\]')
EXPR = re.compile(r'\s*(window|root)((?:\s*\[\s*"[^"\\]+"_id\s*\])+)\s*(?:\.\s*(\w*))?\s*')


def storage(t):
    while t.name in WRAPPERS:
        t = t.args[0]
    return t


def key(t):
    return json.loads(t.args[0].name)


def shape(t):
    if t.name in BOXES:
        return t.args[3:]
    if t.name in ('Mk::wg2::Card', 'Mk::wg2::Collapsing'):
        return (storage(t.args[1]),)
    return ()


def describe(t):
    if shape(t):
        return f'{t.name}<{t.args[0].name},...>&'
    if t.name == 'Mk::wg2::PageBook':
        return None
    value = t.text()
    return value + '&' if '?' not in value else None


@dataclass
class Node:
    slot: Type
    obj: Type
    result: str | None
    children: dict = field(default_factory=dict)
    members: dict = field(default_factory=dict)
    site: dict | None = None
    forwarded: bool = False


class Index:
    def __init__(self, graph):
        self.graph = graph
        self.entries = []
        self.members = {}
        self.sites = {}
        self.stats = {}
        self.jobs = {}
        view = self.entry(MAIN, 'field', 'window', 'voc::ui::MainWindow')
        alias = self.entry(LAYOUT, 'alias', 'View', 'voc::ui::main_ui')
        page = self.entry(SETTINGS, 'field', 'root', 'voc::ui::SettingsPage')
        if alias != view:
            raise ValueError('decoded main_ui::View and MainWindow::window trees differ')
        self.path_root = self.entry(COMPONENTS, 'field', 'root', 'voc::ui::PathRow')
        for mod in (LAYOUT, SETTINGS, COMPONENTS):
            self.factory_sites(mod)
        self.roots = {}
        for name, root, mod in [('window',view,LAYOUT), ('root',page,SETTINGS)]:
            counts = Counter()
            self.roots[name] = self.node(storage(root), mod, counts)
            self.stats[name] = dict(counts)
        f = graph.units[WORKFLOWS]
        for i, row in indices(f, 'decl.field'):
            if graph.declaration(WORKFLOWS, row[4]).name != 'voc::App':
                continue
            obj = graph.type(WORKFLOWS, row[3])
            if obj.name == 'voc::tasks::Latest':
                self.jobs[f.string(row[0])] = dict(location=f.location(row), **graph.poll(obj))

    def entry(self, *args):
        obj, info = self.graph.entry(*args)
        self.entries.append(info)
        return obj

    def factory_sites(self, mod):
        """Match a BoxSpec's immediate storage sequence and argument ordinal, never a global id."""
        g = self.graph
        f = g.units[mod]
        for i, call in indices(f, 'expr.call'):
            spec = g.call_type(mod, call)
            if spec.name != 'Mk::ui::BoxSpec':
                continue
            parent = storage(spec)
            kids = shape(parent)
            if not kids:
                continue
            args = list(g.unpack(f, call[4]))
            if len(args) == len(kids) + 1 and args[0] & 63 == 24:
                args.pop(0)  # indirect result
            if len(args) != len(kids):
                continue
            for slot, arg in zip(kids, args):
                for j in g.calls_below(mod, arg):
                    child_call = f.row('expr.call', j)
                    t = g.call_type(mod, child_call)
                    if t.name == 'Mk::ui::ComponentSpec':
                        if slot.name != COMPONENT or t.args[0] != slot.args[0]:
                            continue
                    elif t.name in ('Mk::ui::CaptionSpec','Mk::ui::WidgetSpec'):
                        if t.args[0] != slot:
                            continue
                    else:
                        continue
                    site = dict(module=mod, parent_call=i, child_call=j,
                                location=f.location((0, child_call[0])), column0=child_call[1])
                    sig = (mod, parent.name, key(parent), tuple(key(k) for k in kids), key(slot))
                    self.sites.setdefault(sig, []).append(site)

    def node(self, slot, mod, counts, inside=False):
        obj = slot.args[1] if slot.name == COMPONENT else slot
        n = Node(slot, obj, describe(obj))
        counts['forwarded_nodes' if inside else 'nodes'] += 1
        if obj.name == 'voc::ui::PathRow':
            # This particular user-defined operator[](auto key) & forwards to root[key].
            n.forwarded = True
            mod, inside = COMPONENTS, True
            slot = storage(self.path_root)
        kids = shape(slot)
        if not kids or n.forwarded:
            if obj.origin not in self.members:
                self.members[obj.origin] = self.graph.direct_members(obj)
            n.members = self.members[obj.origin]
        child_ids = tuple(key(k) for k in kids)
        for child, ident in zip(kids, child_ids):
            if ident in n.children:
                raise ValueError(f'duplicate child id under {key(slot)}: {ident}')
            sub = self.node(child, mod, counts, inside)
            sites = self.sites.get((mod, slot.name, key(slot), child_ids, ident), ())
            if len(sites) == 1:
                sub.site = sites[0]
            n.children[ident] = sub
        return n

    def query(self, expr):
        poll = re.fullmatch(r'\s*(\w+)\s*\.\s*poll\s*\(\s*\)\s*', expr)
        if poll and poll[1] in self.jobs:
            return dict(status='ok', type=self.jobs[poll[1]]['result'])
        match = EXPR.fullmatch(expr)
        if not match:
            return dict(status='unsupported')
        node = self.roots[match[1]]
        for step, token in enumerate(STEP.finditer(match[2]), 1):
            child = node.children.get(token[1])
            if child is None:
                return dict(status='missing_id' if node.children else 'unsupported',
                            step=step, parent=key(node.slot), requested=token[1],
                            candidates=list(node.children))
            node = child
        if not node.result:
            return dict(status='unsupported')
        result = dict(status='ok', type=node.result, site=node.site,
                      complete_type='...' not in node.result)
        if match[3] is not None:
            result['members'] = {name: info for name,info in node.members.items()
                                 if name.startswith(match[3])}
        return result
