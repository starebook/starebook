from __future__ import annotations

import time
from datetime import datetime

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import addresses, service, store
from .config import load_config, normalize_url, save_config

app = FastAPI(title="zlib-compass")


class UrlPayload(BaseModel):
    url: str


class KeyPayload(BaseModel):
    book_key: str


class ProxyPayload(BaseModel):
    proxy: str = ""


@app.on_event("startup")
def startup() -> None:
    store.init_db()


HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>zlib-compass</title>
<style>
:root{--bg:#f7f8fa;--card:#fff;--line:#e5e7eb;--text:#1f2329;--muted:#6b7280;--blue:#2563eb;--green:#15803d;--red:#dc2626}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:var(--bg);color:var(--text)}
header{background:var(--card);border-bottom:1px solid var(--line);padding:13px 24px;display:flex;align-items:center;gap:14px;position:sticky;top:0;z-index:2}
h1{font-size:17px;margin:0;font-weight:600}
main{max-width:1180px;margin:18px auto;padding:0 20px}
.current{background:linear-gradient(135deg,#eff6ff,#fff);border:1px solid #bfdbfe;border-radius:12px;padding:16px 20px;margin-bottom:14px;display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.current-label{color:var(--muted);font-size:12px;width:100%}
.current-url{font-family:ui-monospace,Menlo,monospace;font-size:20px;font-weight:600;color:var(--blue)}
.badge{font-size:12px;padding:2px 9px;border-radius:12px;background:#f1f5f9;color:var(--muted)}
.badge.ok{background:#dcfce7;color:var(--green)}.badge.bad{background:#fee2e2;color:var(--red)}.badge.busy{background:#dbeafe;color:var(--blue)}
.current-actions{margin-left:auto;display:flex;gap:8px;flex-wrap:wrap}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px}
.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
button,select,input{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--text)}
button{cursor:pointer;background:var(--blue);color:#fff;border-color:var(--blue)}button.ghost{background:#fff;color:var(--text)}button:disabled{opacity:.55;cursor:wait}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:12px}tr:hover{background:#f9fafb}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:4px;background:#eef2ff;color:#3730a3}
.seen{background:#f1f5f9;color:#475569}.ok{color:var(--green)}.bad{color:var(--red)}.busy{color:var(--blue)}
a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}
.pager{display:flex;gap:8px;align-items:center;justify-content:flex-end;margin-top:12px}
.hint{color:var(--muted);font-size:12px;margin-top:8px}
.modal{position:fixed;inset:0;background:rgba(15,23,42,.45);display:flex;align-items:center;justify-content:center;z-index:20;padding:20px}
.modal[hidden]{display:none}
.modal-box{background:#fff;border-radius:12px;width:min(780px,96vw);max-height:84vh;overflow:auto;padding:18px 20px;box-shadow:0 16px 48px rgba(0,0,0,.22)}
.modal-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}
.modal-head b{font-size:16px}
pre.diag{background:#f8fafc;border:1px solid var(--line);border-radius:8px;padding:12px;font-size:12px;white-space:pre-wrap;word-break:break-all;max-height:60vh;overflow:auto}
</style></head><body>
<header><h1>zlib-compass</h1><small>零登录 · 只跳源站 · 不消耗下载额度</small></header>
<main>
<div class="current">
  <div class="current-label">当前使用的地址（点击书名会跳到这个域名）</div>
  <div class="current-url" id="currentUrl">—</div>
  <span class="badge" id="currentState">未知</span>
  <span class="hint" id="currentLatency" style="margin:0"></span>
  <div class="current-actions">
    <select id="addressSelect"></select>
    <button class="ghost" id="applyAddress">切换</button>
    <button id="check">检查连通性</button>
  </div>
</div>
<div class="panel">
  <div class="row">
    <button class="ghost" id="discover">从公开列表更新地址</button>
    <button class="ghost" id="doctor">诊断网络</button>
    <button class="ghost" id="remove">删除当前地址</button>
  </div>
  <div class="row" style="margin-top:10px">
    <span>本地代理（工具超时但浏览器能开时填，如 http://127.0.0.1:7890；留空=自动读取系统代理）</span>
    <input id="proxy" size="30" placeholder="留空=自动">
    <button class="ghost" id="saveProxy">保存代理</button>
    <input id="newurl" placeholder="添加地址 https://...">
    <button class="ghost" id="add">添加</button>
  </div>
  <div class="hint" id="lastCheck"></div>
</div>
<div class="panel">
  <div class="row">
    <select id="sort"><option value="added">最新添加（官方口径）</option><option value="published">出版时间（官方年份）</option></select>
    <select id="format"><option value="">全部格式</option></select>
    <select id="language"><option value="">全部语言</option></select>
    <select id="category"><option value="">全部分类</option></select>
    <input id="keyword" placeholder="书名关键词">
    <label><input type="checkbox" id="hideClicked"> 隐藏已跳转</label>
    <button class="ghost" id="refresh">刷新数据</button>
  </div>
  <div class="hint" id="status"></div>
  <table><thead><tr><th>书名 / 作者</th><th>分类</th><th>格式</th><th>语言</th><th>年份</th><th>添加序</th><th>状态</th></tr></thead><tbody id="books"></tbody></table>
  <div class="pager"><button class="ghost" id="prev">上一页</button><span id="page"></span><button class="ghost" id="next">下一页</button></div>
</div>
</main>
<div class="modal" id="modal" hidden>
  <div class="modal-box">
    <div class="modal-head"><b id="modalTitle">连通性检查</b><button class="ghost" id="modalClose">关闭</button></div>
    <div id="modalBody"></div>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
let state = {page:1, checking:false, view:null};
async function api(path, opts={}){const r=await fetch(path,opts);return r.json()}
const esc = s => String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function fillSelect(el, items, current){el.innerHTML='';for(const it of items){const o=document.createElement('option');o.value=it.value;o.textContent=it.label||it.value;if(it.value===current)o.selected=true;el.appendChild(o)}}
function params(){return new URLSearchParams({sort:$('sort').value,fmt:$('format').value,language:$('language').value,category:$('category').value,keyword:$('keyword').value,hide_clicked:$('hideClicked').checked,page:state.page})}
function stateOf(p){
  if(!p) return {label:'未知', cls:'badge'};
  if(p.ok) return {label:'正常', cls:'ok'};
  return {label:(p.note||'失败'), cls:'bad'};
}
function openModal(title, html){$('modalTitle').textContent=title;$('modalBody').innerHTML=html;$('modal').hidden=false}
function closeModal(){$('modal').hidden=true}
async function load(){
  const d=await api('/api/view?'+params());
  state.view=d;
  const probeMap=Object.fromEntries(d.probes.map(p=>[p.url,p]));
  const cur=probeMap[d.selected], st=stateOf(cur);
  $('currentUrl').textContent=d.selected;
  $('currentState').textContent=st.label;
  $('currentState').className='badge '+(st.cls==='badge'?'':st.cls);
  $('currentLatency').textContent=(cur&&cur.latency_ms!=null)?cur.latency_ms+'ms':'';
  fillSelect($('addressSelect'), d.pool.map(u=>({value:u,label:u})), d.selected);
  if(!$('proxy').value) $('proxy').value=d.proxy||'';
  fillSelect($('format'), [{value:'',label:'全部格式'},...d.formats.map(x=>({value:x}))], $('format').value);
  fillSelect($('language'),[{value:'',label:'全部语言'},...d.languages.map(x=>({value:x}))], $('language').value);
  fillSelect($('category'),[{value:'',label:'全部分类'},...d.categories.map(c=>({value:String(c.id),label:c.name}))], $('category').value);
  $('lastCheck').textContent=d.last_check?`上次检查：${d.last_check}`+(d.probes.some(p=>p.note==='浏览器验证页，需本机复查')?'（存在需本机复查的地址）':''):'尚未检查地址';
  $('books').innerHTML=d.items.map(b=>`<tr><td><a href="${esc(b.url)}" target="_blank" data-key="${esc(b.book_key)}">${esc(b.title)}</a><div class="hint">${esc((b.authors||[]).join(', '))}</div></td><td>${esc(b.category)}</td><td>${esc(b.format)}</td><td>${esc(b.language)}</td><td>${b.year||''}</td><td>${b.added_rank}</td><td><span class="tag ${b.clicked?'seen':''}">${b.clicked?'已跳转':'未跳转'}</span></td></tr>`).join('');
  document.querySelectorAll('#books a[data-key]').forEach(a=>a.addEventListener('click',async()=>{await api('/api/click',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({book_key:a.dataset.key})});a.parentElement.parentElement.querySelector('.tag').textContent='已跳转';a.parentElement.parentElement.querySelector('.tag').classList.add('seen')}));
  $('page').textContent=`第 ${d.page} / ${d.pages} 页，共 ${d.total} 本`;
  $('status').innerHTML=d.errors.length?`抓取失败：${esc(d.errors.join('；'))}<br>分类页无法读取时，请点「诊断网络」确认是代理问题还是站点验证问题。`:'';
}
function act(path, body){return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}).then(load)}
function renderCheckResults(r){
  const ok=r.results.filter(x=>x.ok).length;
  let h=`<div class="hint" style="margin:0 0 10px">检查完成：${ok}/${r.results.length} 个可用，耗时 ${r.elapsed_ms}ms</div>`;
  h+='<table><thead><tr><th>地址</th><th>状态</th><th>耗时</th><th>操作</th></tr></thead><tbody>';
  for(const x of r.results){
    h+=`<tr><td style="font-family:monospace;font-size:12px">${esc(x.url)}</td><td class="${x.ok?'ok':'bad'}">${esc(x.ok?'正常':(x.note||'失败'))}</td><td>${x.latency_ms??'-'}ms</td><td><button class="ghost" data-sel="${esc(x.url)}">设为当前</button></td></tr>`;
  }
  h+='</tbody></table>';
  $('modalBody').innerHTML=h;
  $('modalBody').querySelectorAll('button[data-sel]').forEach(b=>b.onclick=async()=>{await act('/api/select',{url:b.dataset.sel});closeModal()});
}
async function check(){
  if(state.checking)return;
  state.checking=true;
  const btn=$('check');btn.disabled=true;btn.textContent='检查中…';
  const pool=(state.view&&state.view.pool)||[];
  let h='<div class="hint" style="margin:0 0 10px">正在检查全部地址，请稍候…（只访问首页，不消耗下载额度）</div>';
  h+='<table><tbody>'+pool.map(u=>`<tr><td style="font-family:monospace;font-size:12px">${esc(u)}</td><td class="busy">检查中…</td></tr>`).join('')+'</tbody></table>';
  openModal('连通性检查', h);
  try{
    const r=await api('/api/check',{method:'POST'});
    renderCheckResults(r);
    await load();
  }finally{btn.disabled=false;btn.textContent='检查连通性';state.checking=false;}
}
async function doctor(){
  openModal('网络诊断','<div class="hint">正在诊断，请稍候…</div>');
  try{const r=await api('/api/doctor',{method:'POST'});$('modalBody').innerHTML='<pre class="diag">'+esc(r.text)+'</pre>';}
  catch(e){$('modalBody').innerHTML='<div class="bad">诊断失败：'+esc(e)+'</div>';}
}
$('check').onclick=check;
$('doctor').onclick=doctor;
$('modalClose').onclick=closeModal;
$('modal').onclick=e=>{if(e.target===$('modal'))closeModal()};
$('discover').onclick=()=>act('/api/discover');
$('add').onclick=()=>act('/api/address',{url:$('newurl').value}).then(()=>{$('newurl').value=''});
$('remove').onclick=()=>act('/api/address/remove',{url:$('addressSelect').value});
$('applyAddress').onclick=()=>act('/api/select',{url:$('addressSelect').value});
$('saveProxy').onclick=()=>act('/api/config',{proxy:$('proxy').value.trim()});
$('refresh').onclick=()=>act('/api/refresh');
$('prev').onclick=()=>{state.page=Math.max(1,state.page-1);load()};
$('next').onclick=()=>{state.page++;load()};
['sort','format','language','category','hideClicked'].forEach(id=>$(id).onchange=()=>{state.page=1;load()});
$('keyword').oninput=()=>{state.page=1;load()};
load();
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(HTML)


@app.get("/api/view")
def view(
    sort: str = "added",
    fmt: str = "",
    language: str = "",
    category: str = "",
    keyword: str = "",
    hide_clicked: bool = False,
    page: int = 1,
    force: bool = False,
) -> dict:
    cfg = load_config()
    books = service.query_books(
        cfg, sort, fmt, language, category, keyword, hide_clicked, page, force
    )
    probes = store.list_probes()
    probes.sort(key=lambda p: (not p["ok"], p["latency_ms"] or 10**9))
    last_check = (
        datetime.fromtimestamp(max(p["checked_at"] for p in probes)).strftime(
            "%H:%M:%S"
        )
        if probes
        else ""
    )
    return {
        **books,
        "selected": cfg["selected"],
        "pool": [item["url"] for item in cfg.get("pool", [])],
        "probes": probes,
        "proxy": cfg.get("proxy", ""),
        "last_check": last_check,
    }


@app.post("/api/check")
def check() -> dict:
    started = time.perf_counter()
    results = addresses.check_all(load_config())
    return {
        "ok": True,
        "results": results,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


@app.post("/api/doctor")
def doctor() -> dict:
    return {"ok": True, "text": addresses.diagnose(load_config())}


@app.post("/api/config")
def update_config(payload: ProxyPayload) -> dict:
    cfg = load_config()
    cfg["proxy"] = payload.proxy.strip()
    save_config(cfg)
    return {"ok": True}


@app.post("/api/discover")
def discover() -> dict:
    cfg = load_config()
    added = addresses.discover(cfg)
    addresses.check_all(cfg)
    return {"ok": True, "added": added}


@app.post("/api/address")
def add_address(payload: UrlPayload) -> dict:
    cfg = load_config()
    url = normalize_url(payload.url)
    if not any(item["url"] == url for item in cfg.get("pool", [])):
        cfg.setdefault("pool", []).append({"url": url, "note": "手动添加"})
        save_config(cfg)
    return {"ok": True}


@app.post("/api/address/remove")
def remove_address(payload: UrlPayload) -> dict:
    cfg = load_config()
    url = normalize_url(payload.url)
    cfg["pool"] = [item for item in cfg.get("pool", []) if item["url"] != url]
    if cfg.get("selected") == url and cfg["pool"]:
        cfg["selected"] = cfg["pool"][0]["url"]
    save_config(cfg)
    return {"ok": True}


@app.post("/api/select")
def select_address(payload: UrlPayload) -> dict:
    cfg = load_config()
    cfg["selected"] = normalize_url(payload.url)
    save_config(cfg)
    return {"ok": True}


@app.post("/api/click")
def click(payload: KeyPayload) -> dict:
    store.mark_clicked(payload.book_key)
    return {"ok": True}


@app.post("/api/refresh")
def refresh() -> dict:
    service.build_digest(load_config(), force=True)
    return {"ok": True}
