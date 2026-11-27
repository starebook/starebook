from __future__ import annotations

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import addresses, service, store
from .config import load_config, normalize_url, save_config

app = FastAPI(title="zlib-compass")


class UrlPayload(BaseModel):
    url: str


class KeyPayload(BaseModel):
    book_key: str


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
header{background:var(--card);border-bottom:1px solid var(--line);padding:14px 24px;display:flex;align-items:center;gap:14px;position:sticky;top:0;z-index:2}
h1{font-size:17px;margin:0;font-weight:600}small{color:var(--muted)}
main{max-width:1180px;margin:18px auto;padding:0 20px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px}
.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
button,select,input{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--text)}
button{cursor:pointer;background:var(--blue);color:#fff;border-color:var(--blue)}button.ghost{background:#fff;color:var(--text)}button:disabled{opacity:.5}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:12px}tr:hover{background:#f9fafb}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:4px;background:#eef2ff;color:#3730a3}
.seen{background:#f1f5f9;color:#475569}.ok{color:var(--green)}.bad{color:var(--red)}
a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}
.pager{display:flex;gap:8px;align-items:center;justify-content:flex-end;margin-top:12px}
.hint{color:var(--muted);font-size:12px;margin-top:8px}
</style></head><body>
<header><h1>zlib-compass</h1><small>零登录 · 只跳源站 · 不消耗下载额度</small></header>
<main>
<div class="panel">
  <div class="row">
    <span>当前地址</span><select id="address"></select>
    <button class="ghost" id="check">检查连通性</button>
    <button class="ghost" id="discover">从公开列表更新地址</button>
    <input id="newurl" placeholder="添加地址 https://..."><button class="ghost" id="add">添加</button>
    <button class="ghost" id="remove">删除当前</button>
  </div>
  <div id="probes" class="hint"></div>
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
<script>
const $ = id => document.getElementById(id);
let state = {page:1};
async function api(path, opts={}){const r=await fetch(path,opts);return r.json()}
function fillSelect(el, items, current, label){el.innerHTML='';for(const it of items){const o=document.createElement('option');o.value=it.value;o.textContent=it.label||it.value;if(it.value===current)o.selected=true;el.appendChild(o)}}
function params(){const p=new URLSearchParams({sort:$('sort').value,fmt:$('format').value,language:$('language').value,category:$('category').value,keyword:$('keyword').value,hide_clicked:$('hideClicked').checked,page:state.page});return p}
async function load(){
  const d=await api('/api/view?'+params());
  fillSelect($('address'), d.pool.map(u=>({value:u,label:u})), d.selected);
  fillSelect($('format'), [{value:'',label:'全部格式'},...d.formats.map(x=>({value:x}))], $('format').value);
  fillSelect($('language'),[{value:'',label:'全部语言'},...d.languages.map(x=>({value:x}))], $('language').value);
  fillSelect($('category'),[{value:'',label:'全部分类'},...d.categories.map(c=>({value:String(c.id),label:c.name}))], $('category').value);
  $('probes').textContent = d.probes.map(p=>`${p.url}: ${p.ok?'正常':'失败'} ${p.latency_ms??'-'}ms (${p.note||''})`).join(' | ');
  $('books').innerHTML = d.items.map(b=>`<tr><td><a href="${b.url}" target="_blank" data-key="${b.book_key}">${b.title}</a><div class="hint">${(b.authors||[]).join(', ')}</div></td><td>${b.category}</td><td>${b.format}</td><td>${b.language}</td><td>${b.year||''}</td><td>${b.added_rank}</td><td><span class="tag ${b.clicked?'seen':''}">${b.clicked?'已跳转':'未跳转'}</span></td></tr>`).join('');
  document.querySelectorAll('#books a[data-key]').forEach(a=>a.addEventListener('click',async()=>{await api('/api/click',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({book_key:a.dataset.key})});a.parentElement.parentElement.querySelector('.tag').textContent='已跳转';a.parentElement.parentElement.querySelector('.tag').classList.add('seen')}));
  $('page').textContent=`第 ${d.page} / ${d.pages} 页，共 ${d.total} 本`;
  $('status').textContent=d.errors.length?`部分分类抓取失败：${d.errors.join('；')}`:'';
}
function act(path, body){return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}).then(load)}
$('check').onclick=()=>act('/api/check');
$('discover').onclick=()=>act('/api/discover');
$('add').onclick=()=>act('/api/address',{url:$('newurl').value});
$('remove').onclick=()=>act('/api/address/remove',{url:$('address').value});
$('address').onchange=e=>act('/api/select',{url:e.target.value});
$('refresh').onclick=()=>act('/api/refresh');
$('prev').onclick=()=>{state.page=Math.max(1,state.page-1);load()};
$('next').onclick=()=>{state.page++;load()};
['sort','format','language','category','keyword','hideClicked'].forEach(id=>$(id).onchange=()=>{state.page=1;load()});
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
    return {
        **books,
        "selected": cfg["selected"],
        "pool": [item["url"] for item in cfg.get("pool", [])],
        "probes": probes,
    }


@app.post("/api/check")
def check() -> dict:
    addresses.check_all(load_config())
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
