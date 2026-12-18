"""Offline navigation for the source locations in a completed F12 report."""
import argparse
import csv
import json
from pathlib import Path
from voc_f12 import OUT,ROOT

PAGE = """<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<title>Kwon · mkvoc F12 巡检</title>
<style>
body{font:15px/1.6 'Segoe UI','Microsoft YaHei',sans-serif;color:#223044;background:#f3f6fa;margin:32px auto;padding:0 32px;max-width:1480px}
h1{font-size:25px;margin-bottom:0}header{color:#455676;margin-bottom:24px}nav{display:flex;gap:8px;flex-wrap:wrap}
button,input{padding:10px 14px;border:1px solid #d0dbe9;background:white;border-radius:6px;font:inherit}
button{cursor:pointer}button.on{color:white;background:#124972;border-color:#124972}input{flex:1;min-width:200px}
a{color:#005797;text-decoration:none}a:hover{text-decoration:underline}
table{width:100%;margin:15px 0;border-collapse:collapse;background:#fff}td,th{padding:11px;text-align:left;border-bottom:1px solid #e9eff5;vertical-align:top}
th{background:#e3ebf4;position:sticky;top:0}td:first-child{max-width:340px;overflow-wrap:anywhere}
small{color:#5f7192}code{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}
#count{margin:13px 0}details{max-width:330px}summary{cursor:pointer}
</style>
<h1>mkvoc · F12 巡检</h1>
<header>点击位置可用 VS Code 打开源码。行列从 1 开始。辅助表参与了导航，物理落点不同也可能指向同一符号。
<a href="README.md">查看统计口径</a></header><nav id="tabs"></nav><div id="count"></div>
<table><thead><tr><th>文件与位置</th><th>标识符</th><th>源代码</th><th>Kwon</th><th>Clang 辅助表</th></tr></thead>
<tbody id="body"></tbody></table>
<script>
const [root,groups]=DATA;
const add=(p,tag,s)=>{const e=document.createElement(tag);if(s!==undefined)e.textContent=s;p.appendChild(e);return e};
const el=id=>document.getElementById(id);
const search=document.createElement('input');search.placeholder='筛选路径、符号或源码';
function link(parent,path,line,col){
 let loc=path.replaceAll('\\\\','/');if(!/^[A-Za-z]:/.test(loc))loc=root+'/'+loc;
 const a=add(parent,'a',path.split(/[\\\\/]/).pop()+'  '+line+' ∙ '+col);
 a.href='vscode://file/'+encodeURI(loc).replaceAll('#','%23')+':'+line+':'+col;a.title=loc;
}
function showTargets(parent,hits){
 if(!hits.length)return add(parent,'small','无');
 if(hits.length>1){parent=add(parent,'details');add(parent,'summary',hits.length+' 个候选')}
 for(const hit of hits)link(add(parent,'div'),...hit)
}
let page=0;
function render(){
 el('body').replaceChildren();let count=0;
 const q=search.value.trim().toLowerCase();
 for(const [path,line,col,name,kind,role,status,a,b,text] of groups[page][1]){
  if(q&&!(path+' '+name+' '+text+' '+role+' '+status).toLowerCase().includes(q))continue;
  count++;const tr=add(el('body'),'tr');const file=add(tr,'td');link(file,path,line,col);
  add(add(file,'div'),'small',path.slice(0,path.lastIndexOf('/')));
  const word=add(tr,'td');add(word,'b',name);add(add(word,'div'),'small',kind==='inactive'?'关闭的分支':role);
  if(kind==='evidence')add(add(word,'div'),'small',status);
  add(add(tr,'td'),'code',text.trim());showTargets(add(tr,'td'),JSON.parse(a));showTargets(add(tr,'td'),JSON.parse(b));
 }
 el('count').textContent='共 '+count+' 处';
 document.querySelectorAll('button').forEach((b,i)=>b.classList.toggle('on',page===i));
}
groups.forEach(([name,rows],i)=>{add(el('tabs'),'button',name+' · '+rows.length).onclick=()=>{page=i;render()}});
el('tabs').appendChild(search);search.oninput=render;render();
</script></html>"""


def build(run):
    folder = OUT/run
    groups = []
    def rows(file):
        with (folder/(file+'.csv')).open(encoding='utf-8-sig') as stream:
            return list(csv.reader(stream))[1:]
    if (folder/'verified-results.csv').is_file():
        verified = rows('verified-results')
        for status in ('唯一落点','多实例','待复核'):
            subset = [[*r[:4],'evidence',r[4],r[5],*r[7:10]] for r in verified if r[4]==status]
            if subset:
                groups.append(('重载与模板 · '+status,subset))
    elif (folder/'overlap.csv').is_file():
        groups.append(('候选待确认',rows('overlap')))
    if (folder/'adjudication.csv').is_file():
        names = {'msvc-ifc+usr':'标准库完整定义','class-usr':'头文件类型身份','namespace':'同一命名空间',
                 'namespace-vs-macro':'命名空间与宏','class-body':'类定义与前置声明',
                 'declaration-body':'函数声明与实现','platform':'条件编译分支',
                 'lexical-return':'类外前置返回类型','open':'待核对'}
        attempts = {'原分歧复核':[],'新增完整定义':[]}
        for row in rows('adjudication'):
            group = '原分歧复核' if row[4]=='1' else '新增完整定义'
            attempts[group].append([*row[:4],'evidence',names.get(row[5],row[5]),row[6],
                                    json.dumps([row[7:10]] if row[7] else []),json.dumps([row[10:13]]),row[13]])
        groups.extend(attempts.items())
    for file,name in [('unresolved','无目标'),('candidates','多个候选'),('different-targets','原始坐标不同')]:
        groups.append((name,rows(file)))
    data = json.dumps([ROOT.as_posix(),groups],ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    (folder/'review.html').write_text(PAGE.replace('=DATA;','='+data+';'),encoding='utf-8')


if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('run')
    build(cli.parse_args().run)
