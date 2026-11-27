from __future__ import annotations

import time
from datetime import datetime

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import addresses, checker, service, store
from .config import load_config, normalize_url, save_config

app = FastAPI(title="zlib-compass")


class UrlPayload(BaseModel):
    url: str


class KeyPayload(BaseModel):
    book_key: str


class ProxyPayload(BaseModel):
    proxy: str = ""


class CheckStartPayload(BaseModel):
    urls: list[str] = []
    scope: str = "current"


class TaskPayload(BaseModel):
    task_id: str


@app.on_event("startup")
def startup() -> None:
    store.init_db()


HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>zlib-compass</title>
<style>
:root{--bg:#f7f8fa;--card:#fff;--line:#e5e7eb;--text:#1f2329;--muted:#6b7280;--blue:#2563eb;--green:#15803d;--red:#dc2626;--amber:#b45309}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:var(--bg);color:var(--text)}
header{background:var(--card);border-bottom:1px solid var(--line);padding:13px 24px;display:flex;align-items:center;gap:14px;position:sticky;top:0;z-index:2}
h1{font-size:17px;margin:0;font-weight:600}
main{max-width:1200px;margin:18px auto;padding:0 20px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px}
.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
button,select,input{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--text)}
button{cursor:pointer;background:var(--blue);color:#fff;border-color:var(--blue)}button.ghost{background:#fff;color:var(--text)}button.mini{padding:4px 9px;font-size:12px}button:disabled{opacity:.55;cursor:wait}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:12px}tr:hover{background:#f9fafb}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:4px;background:#eef2ff;color:#3730a3}
.seen{background:#f1f5f9;color:#475569}
.ok{color:var(--green)}.bad{color:var(--red)}.busy{color:var(--blue)}.warn{color:var(--amber)}
a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}
.pager{display:flex;gap:8px;align-items:center;justify-content:flex-end;margin-top:12px}
.hint{color:var(--muted);font-size:12px;margin-top:8px}
.section-title{font-size:13px;font-weight:600;color:var(--muted);margin:0 0 10px}
.current{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.current-url{font-family:ui-monospace,Menlo,monospace;font-size:20px;font-weight:600;color:var(--blue)}
.badge{font-size:12px;padding:2px 9px;border-radius:12px;background:#f1f5f9;color:var(--muted)}
.badge.ok{background:#dcfce7;color:var(--green)}.badge.bad{background:#fee2e2;color:var(--red)}.badge.busy{background:#dbeafe;color:var(--blue)}
.current-actions{margin-left:auto;display:flex;gap:8px;flex-wrap:wrap}
.modal{position:fixed;inset:0;background:rgba(15,23,42,.45);display:flex;align-items:center;justify-content:center;z-index:20;padding:20px}
.modal[hidden]{display:none}
.modal-box{background:#fff;border-radius:12px;width:min(820px,96vw);max-height:84vh;overflow:auto;padding:18px 20px;box-shadow:0 16px 48px rgba(0,0,0,.22)}
.modal-head{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}
.modal-head b{font-size:16px}
pre.diag{background:#f8fafc;border:1px solid var(--line);border-radius:8px;padding:12px;font-size:12px;white-space:pre-wrap;word-break:break-all;max-height:60vh;overflow:auto}
.addr{display:flex;flex-wrap:wrap;gap:9px;align-items:center;padding:8px 0;border-bottom:1px solid #f1f3f5}
.addr:last-child{border-bottom:0}.addr .url{font-family:ui-monospace,Menlo,monospace;font-size:12px;flex:1;min-width:220px;word-break:break-all}
.addr.current-row{background:#f0f7ff;border-radius:6px;padding:8px;margin:0 -8px}
.fmt{padding:1px 7px;border-radius:4px;font-size:11px;font-weight:600}
.fmt-EPUB{background:#ede9fe;color:#6d28d9}.fmt-PDF{background:#fee2e2;color:#b91c1c}.fmt-MOBI{background:#dcfce7;color:#15803d}
.fmt-AZW3{background:#fef3c7;color:#b45309}.fmt-DJVU{background:#e0f2fe;color:#0369a1}.fmt-TXT{background:#f1f5f9;color:#475569}
.fmt-OTHER{background:#f3e8ff;color:#7e22ce}
.chk-pending{color:var(--muted)}
.langs{display:flex;flex-wrap:wrap;gap:6px}
.lang-chip{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border:1px solid var(--line);border-radius:14px;font-size:12px;cursor:pointer;user-select:none}
.lang-chip.on{background:#eff6ff;border-color:#93c5fd;color:var(--blue)}
.lang-chip input{margin:0;padding:0;width:auto;height:auto}
</style></head><body>
<header><h1>zlib-compass</h1><small>零登录 · 只跳源站 · 不消耗下载额度</small></header>
<main>
<div class="panel">
  <div class="current">
    <div style="width:100%;color:var(--muted);font-size:12px">当前使用的地址（点击书名会跳到这个域名）</div>
    <div class="current-url" id="currentUrl">—</div>
    <span class="badge" id="currentState">未知</span>
    <span class="hint" id="currentLatency" style="margin:0"></span>
    <div class="current-actions">
      <button class="ghost" id="switchBtn">切换地址</button>
      <button id="checkCurrent">检查当前网址</button>
      <button class="ghost" id="cancelCheck" hidden>取消检查</button>
    </div>
  </div>
  <div class="hint" id="lastCheck"></div>
</div>
<div class="panel">
  <div class="row"><button class="ghost" id="discover">从公开列表更新地址</button></div>
  <div class="section-title" style="margin-top:14px">网络健康性及设置</div>
  <div class="row">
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
</div>
<div class="panel">
  <div class="row">
    <select id="sort"><option value="added">最新添加（站点全局 ID）</option><option value="published">出版时间（官方年份）</option></select>
    <select id="format"><option value="">全部格式</option></select>
    <input id="keyword" placeholder="书名关键词">
    <button class="ghost" id="refresh">刷新数据</button>
  </div>
  <div class="row" style="margin-top:10px"><span class="hint" style="margin:0">语言（可多选）：</span><div class="langs" id="langs"></div></div>
  <div class="hint" id="status"></div>
  <table><thead><tr><th>书名 / 作者</th><th>分类</th><th>格式</th><th>大小</th><th>语言</th><th>年份</th><th>状态</th></tr></thead><tbody id="books"></tbody></table>
  <div class="pager"><button class="ghost" id="prev">上一页</button><span id="page"></span><button class="ghost" id="next">下一页</button></div>
</div>
</main>
<div class="modal" id="switchModal" hidden>
  <div class="modal-box">
    <div class="modal-head"><b>切换地址</b><button class="ghost" id="switchClose">关闭</button></div>
    <div id="addressList"></div>
    <div class="row" style="margin-top:14px">
      <button id="checkAll">检查连通性</button>
      <span class="hint" id="allCheckStatus" style="margin:0"></span>
    </div>
  </div>
</div>
<div class="modal" id="diagModal" hidden>
  <div class="modal-box">
    <div class="modal-head"><b>网络诊断</b><button class="ghost" id="diagClose">关闭</button></div>
    <div id="diagBody"><div class="hint">正在诊断，请稍候…</div></div>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
let state = {page:1, view:null, selectedLangs:new Set(), currentTask:null, allTask:null, allTimer:null, curTimer:null};
async function api(path, opts={}){const r=await fetch(path,opts);return r.json()}
const esc = s => String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function fillSelect(el, items, current){el.innerHTML='';for(const it of items){const o=document.createElement('option');o.value=it.value;o.textContent=it.label||it.value;if(it.value===current)o.selected=true;el.appendChild(o)}}
function params(){return new URLSearchParams({sort:$('sort').value,fmt:$('format').value,language:[...state.selectedLangs].join(','),keyword:$('keyword').value,page:state.page})}
function stateOf(p){if(!p)return{label:'未知',cls:'badge'};if(p.ok)return{label:'正常',cls:'ok'};return{label:(p.note||'失败'),cls:'bad'}}
function fmtClass(f){const m={EPUB:'EPUB',PDF:'PDF',MOBI:'MOBI',AZW3:'AZW3',DJVU:'DJVU',TXT:'TXT'};return 'fmt fmt-'+(m[f]||'OTHER')}
function renderLangs(d){
  const box=$('langs');box.innerHTML='';
  for(const l of d.languages){
    const on=state.selectedLangs.has(l);
    box.innerHTML+=`<label class="lang-chip ${on?'on':''}" data-lang="${esc(l)}"><input type="checkbox" ${on?'checked':''}>${esc(l)}</label>`;
  }
  box.querySelectorAll('.lang-chip').forEach(ch=>ch.onclick=e=>{
    e.preventDefault();const l=ch.dataset.lang;
    if(state.selectedLangs.has(l))state.selectedLangs.delete(l);else state.selectedLangs.add(l);
    ch.classList.toggle('on');state.page=1;load();
  });
}
function renderAddrList(d){
  const pm=Object.fromEntries(d.probes.map(p=>[p.url,p]));
  const sorted=[...d.pool].sort((a,b)=>{
    if(a===d.selected)return -1;if(b===d.selected)return 1;
    const pa=pm[a],pb=pm[b];
    if((pa&&pa.ok)!==(pb&&pb.ok))return (pa&&pa.ok)?-1:1;
    return 0;
  });
  $('addressList').innerHTML=sorted.map(u=>{
    const p=pm[u],st=stateOf(p),isCur=u===d.selected;
    const pending=(state.allTask&&state.allTaskUrls&&state.allTaskUrls.includes(u)&&!p);
    const label=pending?'检查中…':st.label;
    const cls=pending?'badge busy':(st.cls==='badge'?'badge':st.cls);
    return `<div class="addr ${isCur?'current-row':''}">
      ${isCur?'<span class="tag">当前</span>':''}
      <span class="url">${esc(u)}</span>
      <span class="${cls}">${esc(label)}</span>
      <span class="hint" style="margin:0">${p&&p.latency_ms!=null?p.latency_ms+'ms':''}</span>
      <button class="ghost mini" data-go="${esc(u)}" ${isCur?'disabled':''}>切换到该地址</button>
    </div>`;
  }).join('');
  $('addressList').querySelectorAll('button[data-go]').forEach(b=>b.onclick=async()=>{
    const btn=b;btn.disabled=true;btn.textContent='切换中…';
    $('currentState').textContent='切换中…';$('currentState').className='badge badge busy';
    await act('/api/select',{url:btn.dataset.go});
    $('switchModal').hidden=true;
  });
}
async function load(){
  const d=await api('/api/view?'+params());
  state.view=d;
  if(state.currentTask===null){
    const cur=(d.probes||[]).find(p=>p.url===d.selected), st=stateOf(cur);
    $('currentUrl').textContent=d.selected;
    $('currentState').textContent=st.label;
    $('currentState').className='badge '+(st.cls==='badge'?'':st.cls);
    $('currentLatency').textContent=(cur&&cur.latency_ms!=null)?cur.latency_ms+'ms':'';
  }
  if(!$('proxy').value)$('proxy').value=d.proxy||'';
  fillSelect($('format'),[{value:'',label:'全部格式'},...d.formats.map(x=>({value:x}))],$('format').value);
  renderLangs(d);
  $('lastCheck').textContent=d.last_check?`上次检查：${d.last_check}`:'尚未检查地址';
  $('books').innerHTML=d.items.map(b=>`<tr><td><a href="${esc(b.url)}" target="_blank" data-key="${esc(b.book_key)}">${esc(b.title)}</a><div class="hint">${esc((b.authors||[]).join(', '))}</div></td><td>${esc(b.category)}</td><td><span class="${fmtClass(b.format)}">${esc(b.format||'-')}</span></td><td>${esc(b.size||'-')}</td><td>${esc(b.language||'-')}</td><td>${b.year||''}</td><td><span class="tag ${b.clicked?'seen':''}">${b.clicked?'已跳转':'未跳转'}</span></td></tr>`).join('');
  document.querySelectorAll('#books a[data-key]').forEach(a=>a.addEventListener('click',async()=>{await api('/api/click',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({book_key:a.dataset.key})});a.parentElement.parentElement.querySelector('.tag').textContent='已跳转';a.parentElement.parentElement.querySelector('.tag').classList.add('seen')}));
  $('page').textContent=`第 ${d.page} / ${d.pages} 页，共 ${d.total} 本`;
  $('status').innerHTML=d.errors.length?`抓取失败：${esc(d.errors.join('；'))}<br>请点「诊断网络」确认原因。`:'';
  if(!$('switchModal').hidden)renderAddrList(d);
}
function act(path,body){return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})}).then(load)}
async function startCheck(urls,scope){
  const r=await api('/api/check/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls,scope})});
  return r.task_id;
}
async function pollTask(taskId,scope){
  if(scope==='current'&&state.curTimer){clearInterval(state.curTimer);state.curTimer=null}
  if(scope==='all'&&state.allTimer){clearInterval(state.allTimer);state.allTimer=null}
  const tick=async()=>{
    const s=await api('/api/check/status?task_id='+encodeURIComponent(taskId));
    if(scope==='current'){
      if(s.state==='running'){
        $('currentState').textContent='检查中…';$('currentState').className='badge badge busy';
        $('currentLatency').textContent='';$('cancelCheck').hidden=false;
      }else{
        $('cancelCheck').hidden=true;state.currentTask=null;
        await load();
      }
    }else{
      state.allTask=s;
      const done=s.results.length;
      $('allCheckStatus').textContent=`检查中 ${done}/${s.total}`+(s.state==='done'?'（完成）':s.state==='cancelled'?'（已取消）':'');
      await load();
    }
    if(s.state!=='running'){
      if(scope==='current'&&state.curTimer){clearInterval(state.curTimer);state.curTimer=null}
      if(scope==='all'&&state.allTimer){clearInterval(state.allTimer);state.allTimer=null}
    }
  };
  await tick();
  const timer=setInterval(tick,700);
  if(scope==='current')state.curTimer=timer;else state.allTimer=timer;
}
$('checkCurrent').onclick=async()=>{
  const url=state.view&&state.view.selected;if(!url)return;
  const id=await startCheck([url],'current');state.currentTask=id;
  await pollTask(id,'current');
};
$('cancelCheck').onclick=async()=>{
  if(!state.currentTask)return;
  await api('/api/check/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task_id:state.currentTask})});
};
$('switchBtn').onclick=()=>{$('switchModal').hidden=false;renderAddrList(state.view)};
$('switchClose').onclick=()=>{$('switchModal').hidden=true};
$('switchModal').onclick=e=>{if(e.target===$('switchModal'))$('switchModal').hidden=true};
$('checkAll').onclick=async()=>{
  const pool=(state.view&&state.view.pool)||[];
  const id=await startCheck(pool,'all');
  state.allTask={state:'running',results:[],total:pool.length};state.allTaskUrls=pool;
  $('allCheckStatus').textContent=`检查中 0/${pool.length}`;
  $('addressList').querySelectorAll('.addr').forEach(el=>el.querySelector('.badge,.ok,.bad')?.classList.add('busy'));
  await pollTask(id,'all');
};
$('doctor').onclick=async()=>{
  $('diagModal').hidden=false;$('diagBody').innerHTML='<div class="hint">正在诊断，请稍候…</div>';
  const r=await api('/api/doctor',{method:'POST'});
  $('diagBody').innerHTML='<pre class="diag">'+esc(r.text)+'</pre>';
};
$('diagClose').onclick=()=>{$('diagModal').hidden=true};
$('diagModal').onclick=e=>{if(e.target===$('diagModal'))$('diagModal').hidden=true};
$('discover').onclick=()=>act('/api/discover');
$('add').onclick=()=>act('/api/address',{url:$('newurl').value}).then(()=>{$('newurl').value=''});
$('remove').onclick=()=>act('/api/address/remove',{url:state.view&&state.view.selected});
$('saveProxy').onclick=()=>act('/api/config',{proxy:$('proxy').value.trim()});
$('refresh').onclick=()=>act('/api/refresh?force=1');
$('prev').onclick=()=>{state.page=Math.max(1,state.page-1);load()};
$('next').onclick=()=>{state.page++;load()};
['sort','format'].forEach(id=>$(id).onchange=()=>{state.page=1;load()});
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
    keyword: str = "",
    page: int = 1,
    force: bool = False,
) -> dict:
    cfg = load_config()
    books = service.query_books(cfg, sort, fmt, language, "", keyword, False, page, force)
    probes = store.list_probes()
    last_check = (
        datetime.fromtimestamp(max(p["checked_at"] for p in probes)).strftime("%H:%M:%S")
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


@app.post("/api/check/start")
def check_start(payload: CheckStartPayload) -> dict:
    cfg = load_config()
    urls = payload.urls or [cfg["selected"]]
    auto_switch = payload.scope == "all"
    return {"task_id": checker.start(urls, auto_switch=auto_switch)}


@app.get("/api/check/status")
def check_status(task_id: str) -> dict:
    return checker.status(task_id)


@app.post("/api/check/cancel")
def check_cancel(payload: TaskPayload) -> dict:
    return {"ok": checker.cancel(payload.task_id)}


@app.post("/api/check")
def check() -> dict:
    """Synchronous check kept for CLI-ish callers."""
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
