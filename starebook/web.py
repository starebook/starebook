from __future__ import annotations

import html
import json
import time
from datetime import datetime

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import (addrbook, addresses, catchup, checker, library, service, store,
               subcat, window, zh_channel)
from .config import load_config, normalize_url, save_config

app = FastAPI(title="StareBook")


class UrlPayload(BaseModel):
    url: str


class AddressPayload(BaseModel):
    """v1.4.1 accepts a single ``url`` and/or a batch in ``urls``.

    Both are kept so the old one-address form (settings dialog, bookmarks) and
    the new multi-line textarea post to the same endpoint.
    """

    url: str = ""
    urls: list[str] = []


class SourcePatchPayload(BaseModel):
    url: str | None = None
    title: str | None = None


class KeyPayload(BaseModel):
    # v1.3 sends the stable book_uid; the legacy field is kept so older
    # clients / bookmarks keep working after the upgrade.
    book_uid: str = ""
    book_key: str = ""


class ProxyPayload(BaseModel):
    # Both optional: each control saves only its own field. ``None`` means
    # "leave this setting alone", so toggling one cannot wipe the other.
    proxy: str | None = None
    allow_pow: bool | None = None


class CheckStartPayload(BaseModel):
    urls: list[str] = []
    scope: str = "current"


class TaskPayload(BaseModel):
    task_id: str


# Bump this whenever the cached payloads change shape. Older page caches may
# hold an empty/throttled response that a previous version wrote; replaying it
# would look like "the site has no books" for another 30 minutes after an
# upgrade. Purging both caches once is cheaper than explaining that.
CACHE_SCHEMA = "4"


@app.on_event("startup")
def startup() -> None:
    store.init_db()
    if store.get_meta("cache_schema") != CACHE_SCHEMA:
        try:
            # Read the current list first: the purge below also matches the
            # last-good key, so the snapshot must be taken before it.
            previous = store.latest_cache("digest:")
            # v1.3: import v1.2 digest caches into the permanent book library
            # and re-key clicked / ingested / subcat state from the per-domain
            # URL hash to the stable book_uid BEFORE deleting those caches.
            library.migrate_legacy()
            store.delete_cache("page:")
            store.delete_cache("digest:")
            service.seed_last_good_from_cache(previous)
            store.set_meta("cache_schema", CACHE_SCHEMA)
        except Exception:
            pass
    # v1.4 one-time init is deliberately SEPARATE from cache_schema: bumping
    # that value would replay the v1.3 cache purge/migration and could leave
    # the panel empty right when the user's VPN is off.
    # v1.4 init is idempotent and independent of cache_schema. The seen store
    # archives the retired global cursor instead of replaying it, so the
    # per-batch model can never hide a book on upgrade.
    # archive_all_as_seen() is a user-approved ONE-TIME cut: everything already
    # collected becomes "browsed" so only future fetch batches show up. It has
    # its own marker, so it never touches books added after this boot.
    try:
        window.ensure_baseline()
        window.cleanup_orphans()
        window.ensure_seen_store()
        window.archive_all_as_seen()
    except Exception:
        pass


HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>StareBook</title>
<style>
:root{--bg:#f7f8fa;--card:#fff;--line:#e5e7eb;--text:#1f2329;--muted:#6b7280;--blue:#2563eb;--green:#15803d;--red:#dc2626;--amber:#b45309}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:var(--bg);color:var(--text)}
header{background:var(--card);border-bottom:1px solid var(--line);padding:11px 24px;display:flex;align-items:center;gap:14px;min-height:47px;flex-wrap:wrap}
h1{font-size:17px;margin:0;font-weight:600}
main{max-width:1200px;margin:18px auto;padding:0 20px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:14px}
.filter-panel{position:sticky;top:0;z-index:5;box-shadow:0 3px 12px rgba(15,23,42,.08)}
/* Fetch time / coverage / subcat progress / errors scroll away with the list.
   Only the filter controls and the stats line above stay pinned. */
.meta-panel{padding:0 17px;margin:-4px 0 10px}
.meta-line{display:flex;flex-wrap:wrap;gap:2px 14px}
.meta-panel .hint{margin:4px 0 0}
.meta-panel .busy-strip{margin-top:7px}
#coverage:empty,#status:empty{display:none}
/* v1.4 A: sits directly under the current-address row, so the re-check
   notice reads as part of the address it refers to (visual continuity). */
.link-notice{margin-top:8px;padding:7px 10px;border-radius:6px;font-size:12px;line-height:1.5;background:#fff7ed;border:1px solid #fed7aa;color:#92400e}
.link-notice[hidden]{display:none}
.link-notice b{font-weight:600}
/* v1.4.1: address-availability notice, directly under the address row */
.addr-tip{margin-top:8px;padding:8px 10px;border-radius:6px;font-size:13px;line-height:1.6;background:#fffbeb;border:1px solid #fde68a;color:#92400e;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.addr-tip[hidden]{display:none}
.addr-tip.bad{background:#fef2f2;border-color:#fecaca;color:#991b1b}
.addr-tip b{font-weight:600}
/* v1.4.1: first-run card, sits exactly where the book list would be */
.onboard{padding:2px 2px 10px}
.onboard h2{font-size:16px;margin:4px 0 6px}
.onboard-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin-top:12px}
.onboard-card{border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:#fcfdff}
.onboard-card b{font-size:14px}
.onboard-card textarea{width:100%;margin:8px 0;font:inherit;padding:7px 9px;border:1px solid var(--line);border-radius:6px;resize:vertical}
.onboard-foot{margin-top:12px;font-size:12px;color:var(--muted)}
/* v1.4.1: address switch dialog -- pool / manual / list pages */
.sec{font-size:13px;font-weight:600;color:#374151;margin:16px 0 6px;padding-top:10px;border-top:1px solid #f1f3f5}
.sec:first-child{border-top:0;padding-top:0;margin-top:4px}
.sec .hint{font-weight:400}
.src-row{border:1px solid #f1f3f5;border-radius:8px;padding:9px 11px;margin-bottom:8px;background:#fcfdff}
.src-head{display:flex;gap:9px;align-items:baseline;flex-wrap:wrap}
.src-head b{font-size:13px}
.src-head .url{font-family:ui-monospace,Menlo,monospace;font-size:11px;color:var(--muted);word-break:break-all}
.src-meta{display:flex;gap:9px;flex-wrap:wrap;align-items:center;margin-top:5px;font-size:12px;color:var(--muted)}
.src-ops{display:flex;gap:6px;margin-left:auto;flex-wrap:wrap}
.src-err{margin-top:5px;font-size:12px;color:var(--red)}
.origin{display:inline-block;font-size:10px;padding:0 5px;border-radius:3px;background:#eef2ff;color:#3730a3;white-space:nowrap}
.origin.manual{background:#ecfdf5;color:#047857}
.origin.deleted{background:#f1f5f9;color:#64748b}
.addr-form{display:flex;gap:8px;align-items:flex-start;margin:6px 0}
.addr-form textarea{flex:1;min-width:0;padding:6px 9px;border:1px solid var(--line);border-radius:6px;resize:vertical;font:inherit}
.addr-msg{font-size:12px;margin:2px 0 8px;color:var(--muted)}
.addr-msg.bad{color:var(--red)}
/* v1.3: the last successful fetch time sits next to the action button so the
   user can judge whether to check for new books. It is no longer in the
   scrolling meta-panel (that caused the same stamp to appear twice). */
.refresh-group{display:flex;align-items:center;gap:9px;margin-left:auto}
.refresh-group .hint{margin:0;white-space:nowrap}
.refresh-group .hint.warn{color:var(--red)}
.table-panel{padding-top:4px}
.selected-cats{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:9px;max-height:96px;overflow:auto}
.selected-cats[hidden]{display:none}
.selcat{display:inline-flex;align-items:center;gap:3px;padding:2px 7px;border-radius:11px;background:#eff6ff;border:1px solid #bfdbfe;color:#1d4ed8;font-size:12px;white-space:nowrap}
.selcat b{cursor:pointer;font-weight:600;color:#60a5fa}
.selcat b:hover{color:#dc2626}
.busy-strip{display:block;margin-top:9px;padding:7px 11px;border-radius:6px;background:#eff6ff;border:1px solid #bfdbfe;color:#1d4ed8;font-size:13px;font-weight:600}
.busy-strip[hidden]{display:none}
.busy-strip::after{content:'';display:inline-block;width:8px;height:8px;margin-left:8px;border-radius:50%;background:#2563eb;animation:pulse 1s infinite}
@keyframes pulse{0%,100%{opacity:.25;transform:scale(.8)}50%{opacity:1;transform:scale(1)}}
.subcat-strip{background:#f5f3ff;border-color:#ddd6fe;color:#6d28d9;display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:34px;box-sizing:border-box;line-height:20px}
.subcat-strip[hidden]{display:none}
.subcat-strip span{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.subcat-strip::after{display:none}
.subcat-strip button{background:#fff;color:#6d28d9;border-color:#c4b5fd}
.zh-strip{background:#eff6ff;border-color:#bfdbfe;color:#1d4ed8}
.zh-strip button{background:#fff;color:#1d4ed8;border-color:#93c5fd}
.view-tabs{display:flex;gap:6px;align-items:center;margin-bottom:9px;flex-wrap:wrap}
.view-tab.on{background:#eef2ff;border-color:#a5b4fc;color:#3730a3;font-weight:600}
.view-tab .n{font-weight:400;opacity:.75}
.lightbox{position:fixed;inset:0;background:rgba(15,23,42,.88);display:flex;align-items:center;justify-content:center;z-index:30;cursor:zoom-out;padding:24px}
.lightbox[hidden]{display:none}
.lightbox img{max-width:94vw;max-height:92vh;object-fit:contain;border-radius:4px;box-shadow:0 12px 48px rgba(0,0,0,.5);cursor:zoom-out}
.row{display:flex;flex-wrap:wrap;gap:9px;align-items:center}
button,select,input{font:inherit;padding:6px 10px;border:1px solid var(--line);border-radius:6px;background:#fff;color:var(--text)}
button{cursor:pointer;background:var(--blue);color:#fff;border-color:var(--blue)}button.ghost{background:#fff;color:var(--text)}button.mini{padding:4px 9px;font-size:12px}button:disabled{opacity:.55;cursor:wait}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500;font-size:12px}tr:hover{background:#f9fafb}
.tag{display:inline-block;font-size:10px;padding:0 5px;border-radius:3px;background:#eef2ff;color:#3730a3;white-space:nowrap}
.tag.seen{background:#f1f5f9;color:#475569}
.tag.new{background:#ffedd5;color:#c2410c;border:1px solid #fed7aa}
.ingest-hint{margin:0 0 8px}
.book-title{display:flex;gap:7px;align-items:baseline;flex-wrap:wrap}
.ok{color:var(--green)}.bad{color:var(--red)}.busy{color:var(--blue)}.warn{color:var(--amber)}
a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}
.pager{display:flex;gap:8px;align-items:center;justify-content:flex-end;margin-top:12px}
.hint{color:var(--muted);font-size:12px;margin-top:8px}
/* Errors are collapsed to one line by default; 27 identical throttle messages
   used to push the whole table below the fold. */
.errbox{border:1px solid #fecaca;background:#fff7f7;color:#991b1b;border-radius:6px;padding:7px 10px;margin-top:8px;font-size:12px}
.errbox .errhead{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.errbox .errhead span{flex:1;min-width:180px}
.errbox button.link{background:transparent;border:0;color:#b45309;padding:0;font-size:12px;text-decoration:underline;cursor:pointer}
.errdetail{margin-top:7px;padding-top:6px;border-top:1px solid #fecaca;max-height:150px;overflow:auto;line-height:1.7}
.errdetail[hidden]{display:none}
.errdetail ul{margin:0;padding-left:18px}
.errdetail li{margin:2px 0;word-break:break-word}
.errdetail .note{color:var(--muted);margin-top:5px}
.current-url{font-family:ui-monospace,Menlo,monospace;font-size:18px;font-weight:600;color:var(--blue);word-break:break-all;text-decoration:none}
.current-url:hover{text-decoration:underline}
.refresh-btn{background:#fff;border-color:#f59e0b;color:#b45309}
.refresh-btn:hover{background:#fffbeb}
.badge{font-size:12px;padding:2px 9px;border-radius:12px;background:#f1f5f9;color:var(--muted)}
.chk{display:flex;align-items:center;gap:7px;font-size:13px;cursor:pointer;user-select:none}
.chk input{width:15px;height:15px;margin:0;cursor:pointer;accent-color:var(--blue)}
.badge.ok{background:#dcfce7;color:var(--green)}.badge.bad{background:#fee2e2;color:var(--red)}.badge.busy{background:#dbeafe;color:var(--blue)}
.badge.warn{background:#fef3c7;color:var(--amber)}
.modal{position:fixed;inset:0;background:rgba(15,23,42,.45);display:flex;align-items:center;justify-content:center;z-index:20;padding:20px}
.modal[hidden]{display:none}
.modal-box{background:#fff;border-radius:12px;width:min(860px,96vw);max-height:84vh;overflow:auto;padding:16px 20px;box-shadow:0 16px 48px rgba(0,0,0,.22)}
.modal-head{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}
.modal-head b{font-size:16px}
.fixed-head{flex:none;padding:14px 18px;border-bottom:1px solid var(--line);background:#fff;border-radius:12px 12px 0 0;margin:0;position:sticky;top:0;z-index:2}
.switch-box{display:flex;flex-direction:column;padding:0;overflow:hidden}
/* min-height:0 + an explicit cap: without the cap the flex child grows to its
   content height, the parent's overflow:hidden clips the tail, and the list
   page section becomes unreachable no matter how the user scrolls. */
.switch-body{overflow:auto;padding:4px 18px 14px;flex:1;min-height:0;max-height:calc(84vh - 104px)}
.switch-status{flex:none;padding:7px 18px;color:var(--muted);font-size:12px;border-bottom:1px solid #f1f3f5}
/* The add area is one block with two ways in, so "how do I add" has a single
   answer instead of two sections competing with the pool list. */
.add-block{border:1px solid var(--line);border-radius:6px;padding:8px 10px;margin:0 0 8px;background:#fcfdff}
.add-line{display:flex;gap:8px;align-items:baseline;margin-bottom:6px;flex-wrap:wrap}
.add-line b{font-weight:600;font-size:13px}
.add-line .hint{margin:0;font-size:11px}
pre.diag{background:#f8fafc;border:1px solid var(--line);border-radius:8px;padding:12px;font-size:12px;white-space:pre-wrap;word-break:break-all;max-height:55vh;overflow:auto}
.addr{display:flex;flex-wrap:wrap;gap:9px;align-items:center;padding:8px 0;border-bottom:1px solid #f1f3f5}
.addr:last-child{border-bottom:0}.addr .url{font-family:ui-monospace,Menlo,monospace;font-size:12px;flex:1;min-width:220px;word-break:break-all}
.addr.current-row{background:#f0f7ff;border-radius:6px;padding:8px;margin:0 -8px}
.fmt{padding:1px 7px;border-radius:4px;font-size:11px;font-weight:600}
.fmt-EPUB{background:#ede9fe;color:#6d28d9}.fmt-PDF{background:#fee2e2;color:#b91c1c}.fmt-MOBI{background:#dcfce7;color:#15803d}
.fmt-AZW3{background:#fef3c7;color:#b45309}.fmt-DJVU{background:#e0f2fe;color:#0369a1}.fmt-TXT{background:#f1f5f9;color:#475569}
.fmt-OTHER{background:#f3e8ff;color:#7e22ce}
.cover{width:36px;height:50px;object-fit:cover;border-radius:3px;border:1px solid var(--line);background:#f1f5f9;flex:none;cursor:zoom-in}
.book-cell{display:flex;gap:9px;align-items:flex-start}
.langs{display:flex;flex-wrap:wrap;gap:6px}
.lang-chip{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border:1px solid var(--line);border-radius:14px;font-size:12px;cursor:pointer;user-select:none}
.lang-chip.on{background:#eff6ff;border-color:#93c5fd;color:var(--blue)}
.lang-chip input{margin:0;padding:0;width:auto;height:auto}
.picker-body{max-height:58vh;overflow:auto}
/* Colour is the primary signal in the picker: a class that actually has books
   gets a blue accent bar + blue count pill, an empty one is greyed out. Without
   this, 39 parents x ~20 children were all the same black text and only the
   tiny "(0)" told them apart. */
.cat-group{border-bottom:1px solid #f1f3f5;padding:8px 0 8px 10px;box-shadow:inset 3px 0 0 transparent}
.cat-group.has-books{box-shadow:inset 3px 0 0 #93c5fd;background:#fbfcff}
.cat-parent{font-weight:600;display:inline-flex;gap:6px;align-items:center;color:#111827}
.cat-parent.cat-empty{color:#9ca3af}
.cat-kids{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:2px 12px;padding:6px 0 0 20px}
.cat-child{display:flex;gap:6px;align-items:center;font-size:12px;color:#374151}
.cat-child.cat-empty{color:#9ca3af}
.cat-child.cat-virtual{opacity:.68}
.cat-child.cat-virtual .hint{font-style:normal}
.cat-child input,.cat-parent input,.lang-chip input,.picker-check input{margin:0;width:auto;height:auto}
.cat-child .hint,.cat-parent .hint{margin:0}
.cat-count{display:inline-block;min-width:24px;text-align:center;padding:0 5px;border-radius:8px;font-size:11px;font-weight:600;line-height:16px;background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;font-variant-numeric:tabular-nums}
.cat-parent .cat-count{background:#dbeafe;color:#1e40af;border-color:#93c5fd}
.cat-count.zero{background:#f3f4f6;color:#9ca3af;border-color:#eceef0;font-weight:400}
.picker-tools{display:flex;gap:10px;align-items:center;margin-bottom:8px}
.picker-tools[hidden]{display:none}
.picker-tools input#pickerSearch{flex:1;min-width:0}
.picker-check{display:inline-flex;gap:5px;align-items:center;font-size:12px;color:#374151;white-space:nowrap;cursor:pointer;user-select:none}
.stats{margin-top:9px;padding:6px 10px;background:#f8fafc;border-radius:6px;color:#475569;font-size:12px}
.skeleton td{color:var(--muted);padding:18px 8px}
.to-top{position:fixed;right:22px;bottom:22px;z-index:8;box-shadow:0 4px 16px rgba(15,23,42,.18)}
.to-top[hidden]{display:none}
/* v1.4: new-books stream, batch grouping, inline preview card, catch-up strip */
.window-strip{background:#fff7ed;border-color:#fed7aa;color:#b45309;display:flex;align-items:center;justify-content:space-between;gap:10px;min-height:34px;font-size:13px;font-weight:600}
.window-strip[hidden]{display:none}
.window-strip::after{display:none}
.window-strip span{flex:1;min-width:0}
.window-strip button{background:#fff;color:#b45309;border-color:#fdba74}
.batch-row td{background:#f8fafc;color:var(--muted);font-size:12px;padding:8px 10px;border-bottom:1px solid var(--line)}
.batch-head{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap;font-weight:400;color:var(--text)}
.batch-head b{font-weight:600}
.batch-head em{color:var(--blue);font-style:normal;font-weight:600}
.batch-head .hint{font-weight:400}
.batch-ops{display:flex;gap:6px;flex:none}
.batch-ops button{background:#fff;font-weight:400}
.detail-row>td{background:#fbfcff;padding:12px 14px;border-bottom:1px solid var(--line)}
.detail-card{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}
.cover-large{width:120px;height:168px;object-fit:cover;border-radius:5px;border:1px solid var(--line);background:#f1f5f9;flex:none;cursor:zoom-in}
.detail-fields{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:6px 14px;flex:1;min-width:220px}
.detail-fields .k{color:var(--muted);font-size:11px}
.detail-fields .v{font-size:13px;word-break:break-word}
.detail-out{margin-top:10px}
.detail-out .hint{margin-left:10px}
/* v1.4 A: per-book provenance of the outbound link, in the preview card. */
.link-via{margin-top:8px;font-size:12px;color:var(--muted);line-height:1.5}
.link-via.warn{color:var(--amber)}
.link-via b{font-weight:600}
.book-open{cursor:pointer}
</style></head><body>
<header><h1>StareBook</h1><small>零登录 · 只跳源站 · 不消耗下载额度</small><button class="ghost mini" id="settingsBtn" style="margin-left:auto">网络设置</button></header>
<main>
<div class="panel" id="addrPanel">
  <div class="row">
    <span class="hint" style="margin:0">当前地址（点击书名会跳到这个域名）</span>
    <a class="current-url" id="currentUrl" href="__SELECTED_HREF__" target="_blank" rel="noopener">__SELECTED_TEXT__</a>
    <span class="badge badge busy" id="currentState">加载中…</span>
    <span class="hint" id="currentLatency" style="margin:0"></span>
    <button class="ghost mini" id="switchBtn">切换地址</button>
    <button class="mini" id="checkCurrent">检查当前网址</button>
    <button class="ghost mini" id="cancelCheck" hidden>取消</button>
  </div>
  <div class="link-notice" id="linkNotice" hidden></div>
  <div class="addr-tip" id="addrTip" hidden></div>
  <div class="hint" id="lastCheck"></div>
</div>
<div class="panel filter-panel" id="filterPanel">
  <div class="view-tabs" id="viewTabs">
    <button class="mini view-tab on" data-mode="new">新书流 <span class="n" id="newCount"></span></button>
    <button class="ghost mini view-tab" data-mode="all">全站最新</button>
    <span class="hint" id="viewHint" style="margin:0"></span>
  </div>
  <div class="row">
    <select id="sort"><option value="added">最新添加（站点全局 ID）</option><option value="published">出版时间（同年按最新添加）</option></select>
    <button class="ghost mini" id="formatBtn">格式（全部）</button>
    <button class="ghost mini" id="langBtn">语言（全部）</button>
    <button class="ghost mini lang-chip" id="zhQuick" title="全站最新里的中文快捷筛选">中文 500</button>
    <button class="ghost mini" id="catBtn">分类（全部）</button>
    <input id="keyword" placeholder="书名 / 作者关键词" size="22">
    <button class="mini" id="searchBtn">搜索</button>
    <button class="ghost mini" id="resetBtn">重置</button>
    <div class="refresh-group">
      <span class="hint" id="lastFetched"></span>
      <button class="ghost mini refresh-btn" id="refreshBtn">检查新书</button>
    </div>
  </div>
  <div class="selected-cats" id="selectedCats" hidden></div>
  <div class="stats" id="stats">正在加载书单，请稍候…</div>
</div>
<div class="meta-panel" id="metaPanel">
  <div class="meta-line">
    <div class="hint" id="coverage"></div>
  </div>
  <div class="hint" id="status"></div>
  <div class="busy-strip" id="loadingStrip">正在加载书单，请稍候…</div>
  <div class="busy-strip subcat-strip" id="subcatStrip" hidden></div>
  <div class="busy-strip zh-strip" id="zhStrip" hidden></div>
</div>
<div class="panel table-panel">
  <div class="onboard" id="onboard" hidden>
    <h2>先添加一个站点地址</h2>
    <div class="hint" style="margin:0">盯书机不内置站点地址。你可以粘贴自己已有的地址，或添加一个包含地址的列表页。</div>
    <div class="addr-tip bad" id="obSrcNote" hidden></div>
    <div class="onboard-grid">
      <div class="onboard-card">
        <b>我有站点地址</b>
        <div class="hint" style="margin:2px 0 0">一行一个，支持一次添加多个。</div>
        <textarea id="obUrls" rows="3" placeholder="https://..."></textarea>
        <button class="mini" id="obSaveAddr">添加</button>
        <div class="addr-msg" id="obAddrMsg"></div>
      </div>
      <div class="onboard-card">
        <b>我有地址列表页</b>
        <div class="hint" style="margin:2px 0 0">粘贴列表页地址后，盯书机会从中提取站点地址。</div>
        <textarea id="obSources" rows="3" placeholder="https://.../README.md"></textarea>
        <button class="mini" id="obSaveSources">添加并更新</button>
        <div class="addr-msg" id="obSrcMsg"></div>
        <div class="hint"><a href="__DOC_URL__" target="_blank" rel="noopener">如何获取地址列表？</a></div>
      </div>
    </div>
    <div class="onboard-foot">本地运行 · 不需要账号 · 无遥测 · 数据只存在你自己的机器上</div>
  </div>
  <div id="bookArea">
  <div class="hint ingest-hint">「新」角标表示这本书是最近才被本地收录的（本地记录，与源站更新时间无关）。以上所有时间均非 Z-Library 上架或更新时间。</div>
  <div class="busy-strip window-strip" id="catchupStrip" hidden></div>
  <div class="hint" id="windowBatchInfo" style="margin:0 0 8px"></div>
  <table><thead><tr><th>状态 / 书名 · 作者</th><th>分类</th><th>格式</th><th>大小</th><th>语言</th><th>年份</th></tr></thead><tbody id="books"><tr class="skeleton"><td colspan="6">正在加载书单…</td></tr></tbody></table>
  <div class="pager"><button class="ghost" id="prev">上一页</button><span id="page"></span><button class="ghost" id="next">下一页</button></div>
  </div>
</div>
</main>
<div class="lightbox" id="lightbox" hidden><img id="lightboxImg" alt="封面大图"></div>
<button class="to-top" id="toTop" hidden>↑ 返回顶部</button>
<div class="modal" id="switchModal" hidden>
  <div class="modal-box switch-box">
    <div class="modal-head fixed-head">
      <b>地址管理</b>
      <div class="row">
        <button class="mini" id="checkAll">检查连通性</button>
        <button class="ghost mini" id="updateAll">更新全部列表页</button>
        <button class="ghost mini" id="switchClose">关闭</button>
      </div>
    </div>
    <div class="switch-status" id="allCheckStatus"></div>
    <div id="addressList" class="switch-body">
      <div class="hint" id="addrSummary" style="margin:0 0 4px"></div>
      <h3 class="sec">地址池 <span class="hint" id="poolCount"></span></h3>
      <div id="poolList"></div>

      <h3 class="sec">添加地址</h3>
      <div class="add-block">
        <div class="add-line"><b>站点地址</b><span class="hint">一行一个；添加后不自动检查，需要时点上面的「检查连通性」</span></div>
        <div class="addr-form">
          <textarea id="manualInput" rows="2" placeholder="https://example.com"></textarea>
          <button class="mini" id="manualAdd">添加</button>
        </div>
        <div class="addr-msg" id="manualMsg"></div>
      </div>
      <div class="add-block">
        <div class="add-line"><b>地址列表页</b><span class="hint">从页面里提取站点地址；列表页由第三方维护，盯书机只读取其中的地址</span></div>
        <div class="addr-form">
          <textarea id="sourceInput" rows="2" placeholder="https://.../README.md"></textarea>
          <button class="mini" id="sourceAdd">添加并更新</button>
        </div>
        <div class="addr-msg" id="sourceMsg"></div>
        <div class="hint" id="srcLine" style="margin:2px 0 0"></div>
      </div>
      <p class="hint" style="margin:2px 0 0">不知道去哪找列表页？见 <a href="__DOC_URL__" target="_blank" rel="noopener">参考地址列表</a>（手动复制，不会自动请求）。</p>
    </div>
  </div>
</div>
<div class="modal" id="pickerModal" hidden>
  <div class="modal-box">
    <div class="modal-head fixed-head">
      <b id="pickerTitle">选择</b>
      <div class="row">
        <button class="ghost mini" id="pickerAll">全选</button>
        <button class="ghost mini" id="pickerNone">清空</button>
        <button class="mini" id="pickerDone">完成</button>
        <button class="ghost mini" id="pickerClose">关闭</button>
      </div>
    </div>
    <div class="picker-tools" id="pickerTools" hidden>
      <input id="pickerSearch" placeholder="搜索分类名称（中文 / English）">
      <label class="picker-check"><input type="checkbox" id="pickerOnlyHas">只看有书的分类</label>
    </div>
    <div class="hint" id="pickerNote" hidden style="margin:0 0 8px"></div>
    <div class="picker-body" id="pickerBody"></div>
  </div>
</div>
<div class="modal" id="settingsModal" hidden>
  <div class="modal-box">
    <div class="modal-head"><b>网络设置</b><button class="ghost mini" id="settingsClose">关闭</button></div>
    <div class="row"><button class="ghost mini" id="doctor">诊断网络</button>
      <span class="hint" style="margin:0">添加、修改、删除地址请用顶部的「切换地址」</span></div>
    <div class="row" style="margin-top:10px">
      <span class="hint" style="margin:0">本地代理（留空 = 自动读取系统代理）</span>
      <input id="proxy" size="28" placeholder="http://127.0.0.1:7897">
      <button class="ghost mini" id="saveProxy">保存代理</button>
    </div>
    <div class="row" style="margin-top:12px;align-items:flex-start">
      <label class="chk"><input type="checkbox" id="allowPow"> 允许通过站点的浏览器验证（JS / PoW）</label>
    </div>
    <div class="hint" style="margin:2px 0 0">部分镜像打开前会先做一次浏览器验证，盯书机默认会自行完成这一步（只发验证所需的计算，不下载任何书）。如果不想代为验证，可以关掉。请自行确认你有权访问该站点。改完立刻生效。</div>
    <pre class="diag" id="diagBody" hidden></pre>
  </div>
</div>
<script>
const $ = id => document.getElementById(id);
let state = {
  page:1, view:null, mode:'new',
  applied:{sort:'added',fmt:'',language:'',category:'',keyword:''},
  draftFmts:new Set(), draftLangs:new Set(), draftCats:new Set(),
  currentTask:null, allTask:null, allTaskUrls:[], allTimer:null, curTimer:null,
  pickerKind:null, retrying:false, busyCount:1, firstLoad:true, onlyHasBooks:false,
  subcatTimer:null, subcatDone:false,
  zhTimer:null, zhDone:false,
  refreshTimer:null, refreshing:false, lastRowsHtml:'',
  detailOpen:new Set(),
  catchupTimer:null, catchupHtml:null, catchupAck:false, catchupDetail:false,
  errOpen:false, switchNotice:''
};
async function api(path, opts={}){const r=await fetch(path,opts);return r.json()}
const esc = s => String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function params(){
  const a=state.applied;
  const p=new URLSearchParams({sort:a.sort,fmt:a.fmt,language:a.language,category:a.category,keyword:a.keyword,page:state.page,mode:state.mode});
  return p
}
function stateOf(p){
  // One label for one fact, wherever it is shown: the header badge and the pool
  // row must not disagree about the same address.
  const st=probeState(p);
  return {label:st.text,cls:st.cls};
}
function fmtClass(f){const m={EPUB:'EPUB',PDF:'PDF',MOBI:'MOBI',AZW3:'AZW3',DJVU:'DJVU',TXT:'TXT'};return 'fmt fmt-'+(m[f]||'OTHER')}
function setBusy(on,text){
  $('loadingStrip').hidden=!on;
  if(text)$('loadingStrip').textContent=text;
  $('refreshBtn').disabled=on;
  $('searchBtn').disabled=on;
  const retry=$('retryBtn');
  if(retry){
    retry.disabled=on;
    retry.textContent=on?'重试中…':'重新抓取全站（会更新新书流）';
  }
}
function normalizeDraftCats(){
  for(const g of (state.view&&state.view.category_tree)||[]){
    const kids=(g.children||[]).map(c=>String(c.id));
    if(!kids.length)continue;
    if(kids.every(id=>state.draftCats.has(id)))state.draftCats.add(String(g.id));
    else state.draftCats.delete(String(g.id));
  }
}
function catFamily(id){
  // Removing a parent chip must remove its children too, otherwise the
  // backend still expands the parent and the list looks unchanged.
  const out=new Set([String(id)]);
  for(const g of (state.view&&state.view.category_tree)||[]){
    if(String(g.id)===String(id))(g.children||[]).forEach(c=>out.add(String(c.id)));
  }
  return out;
}
function renderSelectedCats(){
  const ids=[...new Set((state.applied.category||'').split(',').filter(Boolean))];
  const box=$('selectedCats');
  if(!ids.length||!state.view){box.hidden=true;box.innerHTML='';return}
  const names=new Map();
  for(const g of state.view.category_tree||[]){
    const gname=g.zh||g.name;
    names.set(String(g.id),gname);
    for(const c of g.children||[])
      // Every group has its own "未分类" bucket; prefix the parent name so
      // chips from different groups are not indistinguishable.
      names.set(String(c.id),c.virtual?`${gname} · ${c.zh||c.name}`:(c.zh||c.name));
  }
  box.hidden=false;
  // Keep 清空 next to the label so it is always visible even when the chip
  // list needs its own scrollbar.
  box.innerHTML='<span class="hint" style="margin:0">已选分类（'+ids.length+'）：</span>'+
    '<button class="ghost mini" id="clearCats">清空</button>'+
    ids.map(id=>`<span class="selcat">${esc(names.get(id)||id)}<b data-del="${esc(id)}" title="移除">×</b></span>`).join('');
  box.querySelectorAll('b[data-del]').forEach(b=>b.onclick=()=>{
    catFamily(b.dataset.del).forEach(id=>state.draftCats.delete(id));
    // A half-selected parent must lose its own id too, otherwise the backend
    // expands it back to every child and the list looks unchanged.
    normalizeDraftCats();
    applySearch();  // refresh immediately; no extra "搜索" click needed
  });
  $('clearCats').onclick=()=>{state.draftCats.clear();applySearch()};
}

function renderCoverage(d){
  const parts=[];
  if(d.view==='new'){
    const w=d.window||{};
    parts.push(`未逛 ${d.total} 本 · ${w.batches||0} 个收录批次`);
    if(w.total_seen)parts.push(`已逛 ${w.total_seen} 本（书未删，可到全站最新看）`);
    if(d.subcat_total)parts.push(`已识别 ${d.subcat_covered}/${d.subcat_total} 个二级分类`);
  }else if(d.view==='zh'){
    const m=d.zh||{};
    parts.push(`中文池 ${d.total} 本，来自 ${m.class_count||d.parent_covered||0} 个大类`);
    if(m.paging_requests)parts.push(`翻页 ${m.paging_requests} 次请求`);
    if(m.generated_at)parts.push(`生成于 ${fmtTime(m.generated_at)}（${relTime(m.generated_at)}）`);
    if(d.subcat_total)parts.push(`已识别 ${d.subcat_covered}/${d.subcat_total} 个二级分类（补全 ${d.subcat_filled}/${d.digest_books||0} 本）`);
  }else{
    if(d.parent_total)parts.push(`覆盖 ${d.parent_covered}/${d.parent_total} 个一级大类`);
    parts.push(`可聚合 ${d.total} 本`);
    if(d.subcat_total)parts.push(`已识别 ${d.subcat_covered}/${d.subcat_total} 个二级分类（补全 ${d.subcat_filled}/${d.digest_books||0} 本）`);
  }
  $('coverage').textContent=parts.join(' · ');
}
function updateViewHint(){
  const v=$('viewHint');
  if(state.mode==='new'){
    v.textContent='新书流＝每次检查后新收录、还没逛完的书；按批次分，可标记已逛（书不删）';
  }else if(state.mode==='zh'){
    v.textContent='全站最新 · 只看中文 500：是存量视图，不是今天新上架';
  }else{
    v.textContent='全站最新＝本地全部书的聚合快照，标记已逛不影响这里；「中文 500」是它的快捷筛选';
  }
  // The new-books stream is ordered by local batch, not the site add id.
  $('sort').disabled = state.mode==='new';
}
// One global "when was this list fetched" stamp. Books in one fetch all share
// the same moment, so a per-book time would just repeat the same number.
function fmtTime(ts){
  if(!ts)return '';
  const d=new Date(ts*1000),p=n=>String(n).padStart(2,'0');
  return `${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function relTime(ts){
  if(!ts)return '';
  const s=Math.max(0,Math.round(Date.now()/1000-ts));
  if(s<60)return `${s} 秒前`;
  if(s<3600)return `${Math.round(s/60)} 分钟前`;
  if(s<86400)return `${(s/3600).toFixed(1).replace(/\.0$/,'')} 小时前`;
  return `${Math.floor(s/86400)} 天前`;
}
function renderFetched(d){
  // v1.3: one short stamp next to the "检查新书" button. The user reads it to
  // decide whether a fresh check is worth the requests. No duplicate in the
  // scrolling meta-panel.
  const el=$('lastFetched'),ts=d.fetched_at||0;
  if(!ts){el.textContent='';el.className='hint';return}
  if(d.stale){
    el.className='hint warn';
    el.textContent=`上次成功 ${fmtTime(ts)}（${relTime(ts)}）· 本次未成功`;
  }else{
    el.className='hint';
    el.textContent=`上次抓取 ${fmtTime(ts)}（${relTime(ts)}）`;
  }
  // v1.4 A: the fallback / address-switch notice is rendered by
  // renderLinkNotice() right under the current-address row, never into this
  // scrolling panel. The old wording claimed 分类补全 would fill links in by
  // rotating mirrors; that stopped being true once 检查新书 became
  // single-mirror incremental.
}
function hostOf(u){
  if(!u)return '';
  try{return new URL(u).host||String(u)}catch(e){return String(u)}
}
// v1.4 A: one notice, pinned next to the current address. Zero requests.
// Every mirror uses different book hashes, so switching addresses cannot
// invent a native link -- only a real 「检查新书」 on the new address can.
// Both branches tell the user to do it.
function renderLinkNotice(d){
  const el=$('linkNotice');
  const n=d.link_fallback_total||0;
  const cur=hostOf(d.selected||d.base||'');
  let msg='';
  if(state.switchNotice){
    msg=`切换地址后请重新检查新书，才能采集该地址的原生链接（不同地址的书链接互不相同，切换不自动重拉）。`;
  }else if(n>0){
    msg=`当前地址 <b>${esc(cur)}</b> 有 <b>${n}</b> 本尚未采到原生链接，出站暂时使用其它地址的可用链接（仍可下载）；请重新检查新书补采。`;
  }
  el.hidden=!msg;
  el.innerHTML=msg;
}
function fmtGap(h){
  h=Number(h)||0;
  if(h<1)return `${Math.round(h*60)} 分钟`;
  if(h<48)return `${h.toFixed(1).replace(/\.0$/,'')} 小时`;
  return `${Math.floor(h/24)} 天`;
}
// v1.4: inline preview card. Every field is already in the local library;
// expanding never issues a request and never leaves the page.
// v1.4 A: show, per book, WHICH host the outbound link actually comes from.
// resolve_url() already reports it as link_fallback (the providing mirror);
// empty means the current address has its own native ref.
function linkVia(b){
  const sel=(state.view&&state.view.selected)||'';
  const cur=hostOf(sel);
  const via=hostOf(b.link_fallback||sel);
  const fb=!!b.link_fallback;
  return `<div class="link-via${fb?' warn':''}">出站链接来自 <b>${esc(via||'本地记录')}</b> · 当前地址 <b>${esc(cur||'-')}</b>${fb?' · <b>非当前地址原生链接</b>，请重新检查新书补采':''}</div>`;
}
function detailRow(b){
  const uid=b.book_uid||b.book_key||'';
  const rows=[
    ['出版社', b.publisher||'-'],
    ['分类', b.display_category_zh||b.category||'-'],
    ['出版年', b.year?`${b.year} 年出版`:'-'],
    ['格式', b.format||'-'],
    ['大小', b.size||'-'],
    ['语言', b.language||'-'],
    ['本地收录', b.first_seen_at?`${fmtTime(b.first_seen_at)}（${relTime(b.first_seen_at)}）`:'-'],
    ['状态', b.clicked?'已跳转':'未跳转']
  ];
  const fields=rows.map(([k,v])=>`<div><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join('');
  const cover=b.cover_large||b.cover||'';
  // The CDN often serves only the covers100 variant: our derived covers600
  // URL returns 502. Fall back to the original thumbnail instead of hiding
  // the cover, so the detail card never looks like it lost the book.
  const fallback=b.cover||'';
  return `<tr class="detail-row" data-detail="${esc(uid)}"><td colspan="6"><div class="detail-card">
    ${cover?`<img class="cover-large" src="${esc(cover)}" data-full="${esc(fallback||cover)}" data-fallback="${esc(fallback)}" alt="封面" onerror="if(this.dataset.fallback&&this.src!==this.dataset.fallback){this.src=this.dataset.fallback}else{this.style.display='none'}">`:''}
    <div style="flex:1;min-width:220px">
      <div style="font-size:15px;font-weight:600;margin-bottom:2px">${esc(b.title)}</div>
      <div class="hint" style="margin:0 0 8px">${esc((b.authors||[]).join(', ')||'-')}</div>
      <div class="detail-fields">${fields}</div>
      <div class="detail-out"><a class="read-link" href="${esc(b.url)}" target="_blank" rel="noopener" data-uid="${esc(uid)}">去官网看详情 / 试读 ↗</a><span class="hint">书卡素材全部来自本地书库，展开零请求；点上方按钮才出站。</span></div>
      ${linkVia(b)}
    </div></div></td></tr>`;
}
function toggleDetail(uid){
  const items=(state.view&&state.view.items)||[];
  const b=items.find(x=>(x.book_uid||x.book_key)===uid);
  if(!b)return;
  const sel='#books tr.detail-row[data-detail="'+uid+'"]';
  const existing=document.querySelector(sel);
  if(existing){existing.remove();state.detailOpen.delete(uid);return}
  const anchor=document.querySelector('#books a[data-uid="'+uid+'"]');
  if(!anchor)return;
  const row=anchor.closest('tr');
  if(!row)return;
  row.insertAdjacentHTML('afterend',detailRow(b));
  state.detailOpen.add(uid);
  const detail=row.nextElementSibling;
  const img=detail&&detail.querySelector('img.cover-large');
  if(img)img.onclick=e=>{
    e.preventDefault();e.stopPropagation();
    $('lightboxImg').src=img.src||img.dataset.full||'';$('lightbox').hidden=false;
  };
}
// Event delegation: outbound links inside dynamically inserted preview cards
// work without rebinding on every render.
$('books').addEventListener('click',async e=>{
  const link=e.target.closest('a.read-link');
  if(!link)return;
  const uid=link.dataset.uid||'';
  await api('/api/click',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({book_uid:uid})});
  const anchor=document.querySelector('#books a.book-open[data-uid="'+uid+'"]');
  if(anchor){const st=anchor.parentElement.querySelector('.status-tag');if(st){st.textContent='已跳转';st.classList.add('seen')}}
  const b=((state.view&&state.view.items)||[]).find(x=>(x.book_uid||x.book_key)===uid);
  if(b)b.clicked=true;
  const parts=$('stats').textContent.split(' · ');
  const i=parts.findIndex(p=>p.startsWith('已跳转 '));
  if(i>=0)parts[i]='已跳转 '+((parseInt(parts[i].replace(/\D/g,''))||0)+1)+' 本';
  $('stats').textContent=parts.join(' · ');
});
function catchupStopLabel(r){
  return ({depth:'达到目标页深',known_uid:'碰到已收录书（水线）',
    empty_page:'已翻到该类末页',rate_limited:'站点限流',
    cancelled:'已停止',error:'请求出错'})[r]||r||'—';
}
function catchupDetailHtml(t){
  const pc=t.per_class||{},keys=Object.keys(pc);
  if(!keys.length)return '<div style="margin-top:6px;font-size:12px;opacity:.85">本轮没有发出额外翻页请求（可能立即遇到限流或已停止）。</div>';
  return '<div style="margin-top:6px;font-size:12px;line-height:1.7;opacity:.9">'+keys.map(k=>{
    const p=pc[k]||{};
    return `<div>类 ${esc(k)}：实际翻到 ${p.pages||0} 页 / 预计 ${p.target_pages||0} 页，新增 ${p.new_books||0} 本，${esc(catchupStopLabel(p.stop_reason))}</div>`;
  }).join('')+'</div>';
}
function renderCatchup(d){
  const el=$('catchupStrip'),c=d.catchup||{},t=d.catchup_task||{};
  let html='';
  if(t.state==='running'){
    html=`<span>正在补漏：已完成 ${t.done||0}/${t.total||0} 页请求，新增 ${t.new_books||0} 本…</span><button class="ghost mini" data-catchup="cancel">停止</button>`;
  }else if(t.state==='rate_limited'){
    html='<span>站点限流，补漏已停止；已抓到的书已全部保存，稍后可重试。</span><button class="ghost mini" data-catchup="recheck">重新估算</button>';
    if(state.catchupDetail)html+=catchupDetailHtml(t);
  }else if(t.state==='done'&&!state.catchupAck){
    html=`<span>补漏完成：新增 ${t.new_books||0} 本，共 ${t.requests||0} 页请求、处理 ${t.classes||0} 个大类；更早的未覆盖部分不冒充完整。</span><button class="ghost mini" data-catchup="detail">${state.catchupDetail?'收起明细':'按类明细'}</button><button class="ghost mini" data-catchup="ack">知道了</button>`;
    if(state.catchupDetail)html+=catchupDetailHtml(t);
  }else if(d.view==='new'&&c.needed&&c.extra_requests>0){
    html=`<span>距上次检查 ${fmtGap(c.gap_hours)}。${esc(c.message)}</span><button class="ghost mini" data-catchup="start">开始补漏</button>`;
  }
  el.hidden=!html;
  if(html!==state.catchupHtml){el.innerHTML=html;state.catchupHtml=html}
  if(t.state==='running')pollCatchup();
}
async function pollCatchup(){
  if(state.catchupTimer)return;
  const tick=async()=>{
    let s;
    try{s=await api('/api/catchup/status')}catch(e){return false}
    if(s.state==='running'){
      const el=$('catchupStrip');el.hidden=false;
      const html=`<span>正在补漏：已完成 ${s.done||0}/${s.total||0} 页请求，新增 ${s.new_books||0} 本…</span><button class="ghost mini" data-catchup="cancel">停止</button>`;
      if(html!==state.catchupHtml){el.innerHTML=html;state.catchupHtml=html}
      return true;
    }
    if(state.catchupTimer){clearInterval(state.catchupTimer);state.catchupTimer=null}
    state.catchupHtml=null;
    await load();
    return false;
  };
  if(await tick())state.catchupTimer=setInterval(tick,1200);
}
$('catchupStrip').addEventListener('click',async e=>{
  const b=e.target.closest('button[data-catchup]');
  if(!b)return;
  b.disabled=true;
  const a=b.dataset.catchup;
  if(a==='start'){state.catchupAck=false;state.catchupDetail=false;await api('/api/catchup/start',{method:'POST'});pollCatchup()}
  else if(a==='cancel'){await api('/api/catchup/cancel',{method:'POST'});pollCatchup()}
  else if(a==='ack'){state.catchupAck=true;state.catchupHtml=null;await load()}
  else if(a==='detail'){state.catchupDetail=!state.catchupDetail;state.catchupHtml=null;await load()}
  else {await load()}
});

let lastZhHtml=null;
function renderZhStrip(s){
  const el=$('zhStrip');
  let html='';
  if(s&&s.state==='running'){
    const total=s.total||'…';
    html=`<span>正在补全中文书单：已处理 ${s.done}/${total} 个大类，累计 ${s.zh_total||0} 本，翻页请求 ${s.requests||0} 次；首次需要，之后走缓存。</span><button class="ghost mini" data-zh="cancel">停止</button>`;
  }else if(s&&s.state==='cancelled'){
    html=`<span>中文书单补全已停止（当前 ${s.zh_total||0} 本），下次进入会继续。</span><button class="ghost mini" data-zh="retry">继续补全</button>`;
  }else if(s&&s.stalled){
    html=`<span>中文书单补全暂时没有进展（已处理 ${s.done}/${s.total} 个大类），已自动停止，不影响已有结果。</span><button class="ghost mini" data-zh="retry">重试补全</button>`;
  }
  el.hidden=!html;
  if(html!==lastZhHtml){el.innerHTML=html;lastZhHtml=html}
}
async function pollZh(){
  if(state.zhTimer)return;
  const tick=async()=>{
    let s;
    try{s=await api('/api/zh/status')}catch(e){return false}
    renderZhStrip(s);
    if(s.state==='running')return true;
    if(state.zhTimer){clearInterval(state.zhTimer);state.zhTimer=null}
    if(s.state==='done'){
      if(state.mode==='zh'&&!state.zhDone){state.zhDone=true;await load()}
      renderZhStrip(null);
    }
    return false;
  };
  if(await tick())state.zhTimer=setInterval(tick,1200);
}
let lastSubcatHtml=null;
function renderSubcatStrip(s){
  const el=$('subcatStrip');
  let html='',hidden=true;
  // Show WHY books fail instead of a bare "失败 N", and show how many books
  // were skipped because their subcategory is already cached. Both make the
  // incremental behaviour visible instead of looking like a daily full run.
  const reasons=Object.entries(s.fail_reasons||{}).sort((a,b)=>b[1]-a[1]);
  const reasonTxt=reasons.length
    ? `（原因：${reasons.slice(0,2).map(r=>r[0]+' '+r[1]).join('、')}${reasons.length>2?' 等':''}）`
    : '';
  const cached=s.cached?`已缓存 ${s.cached} 本直接跳过；`:'';
  if(s.state==='running'){
    hidden=false;
    const plain=`正在补全分类信息 ${s.done}/${s.total}（成功 ${s.filled}，失败 ${s.failed}）${reasonTxt}；${cached}只补没有缓存结果的书。`;
    html=`<span title="${esc(plain)}">${plain}</span><button class="ghost mini" id="subcatCancel">停止补全</button>`;
  }else if(s.state==='paused'){
    hidden=false;
    const mins=Math.max(1,Math.ceil((s.retry_after||0)/60));
    const plain=`站点限流，分类补全已暂停（本次成功 ${s.filled} 本）；${cached}约 ${mins} 分钟后刷新页面会自动继续，不影响已有书单。`;
    html=`<span title="${esc(plain)}">${plain}</span><button class="ghost mini" id="subcatRetry">立即重试</button>`;
  }else if(s.state==='cancelled'){
    hidden=false;
    html=`<span>分类补全已停止（${s.filled}/${s.total} 本已完成），下次刷新会继续补未完成的书。</span><button class="ghost mini" id="subcatResume">继续补全</button>`;
  }else if(s.stalled){
    hidden=false;
    html=`<span>分类补全暂时没有进展（已完成 ${s.done}/${s.total} 本），已自动停止，可点右侧重试；不影响正常浏览。</span><button class="ghost mini" id="subcatRetry">重试补全</button>`;
  }
  if(el.hidden!==hidden)el.hidden=hidden;
  // Rebuilding innerHTML on every 900ms poll destroyed the button and caused
  // visible page jumps. Only touch the DOM when the text actually changes.
  if(html!==lastSubcatHtml){el.innerHTML=html;lastSubcatHtml=html}
}
// Event delegation survives innerHTML rewrites, so no re-binding per poll.
$('subcatStrip').addEventListener('click',async e=>{
  const id=e.target&&e.target.id;
  if(id==='subcatCancel'){await api('/api/subcat/cancel',{method:'POST'});pollSubcat()}
  else if(id==='subcatResume'||id==='subcatRetry'){
    await api('/api/subcat/start',{method:'POST'});state.subcatDone=false;pollSubcat()
  }
});
async function pollSubcat(){
  if(state.subcatTimer)return;
  const tick=async()=>{
    let s;
    try{s=await api('/api/subcat/status')}catch(e){return false}
    renderSubcatStrip(s);
    if(s.state==='running')return true;
    if(state.subcatTimer){clearInterval(state.subcatTimer);state.subcatTimer=null}
    if(s.state==='done'&&!state.subcatDone){
      state.subcatDone=true;
      // A stalled task must NOT silently reload: that would immediately start
      // a new backfill and make the strip flash again.
      if(!s.stalled)await load();  // one silent refresh; labels/results appear
    }
    return false;
  };
  if(await tick())state.subcatTimer=setInterval(tick,900);
}

function updatePickerLabels(){
  $('formatBtn').textContent=state.draftFmts.size?`格式（${state.draftFmts.size}）`:'格式（全部）';
  $('langBtn').textContent=state.draftLangs.size?`语言（${state.draftLangs.size}）`:'语言（全部）';
  $('catBtn').textContent=state.draftCats.size?`分类（${state.draftCats.size}）`:'分类（全部）';
}
function openPicker(kind){
  state.pickerKind=kind;
  $('pickerTitle').textContent={format:'选择格式（可多选）',language:'选择语言（可多选）',category:'选择分类（大类 / 小类，可多选）'}[kind];
  $('pickerTools').hidden=kind!=='category';$('pickerSearch').value='';
  $('pickerOnlyHas').checked=!!state.onlyHasBooks;
  const sub=(state.view&&state.view.subcat)||{};
  const note=$('pickerNote');
  note.hidden=kind!=='category';
  if(!note.hidden){
    const missing=(state.view&&state.view.subcat_missing)||0;
    let txt='蓝色数字为该类可筛出的本数，灰色类别本次没有抓到书（选了也筛不出结果）；每个大类下的「未分类」收录尚未识别二级分类的书，因此各小类之和等于大类本数';
    if(missing)txt+=`（当前共 ${missing} 本待补全）`;
    txt+='。';
    if(sub.state==='running')txt+='<br><span class="warn">分类信息正在后台补全，「未分类」里的书会自动归入具体小类；补全完成后列表会自动刷新。</span>';
    note.innerHTML=txt;
  }
  renderPicker();$('pickerModal').hidden=false;
}
function syncCatParents(){
  document.querySelectorAll('#pickerBody .cat-group').forEach(g=>{
    const p=g.querySelector('.cat-parent input');
    const kids=[...g.querySelectorAll('.cat-child input')];
    if(!p||!kids.length)return;
    const on=kids.filter(k=>k.checked).length;
    p.checked=kids.length>0&&on===kids.length;
    p.indeterminate=on>0&&on<kids.length;
    if(p.checked)state.draftCats.add(p.dataset.cat);else state.draftCats.delete(p.dataset.cat);
  });
}
function renderPicker(){
  const kind=state.pickerKind,d=state.view||{};
  if(kind==='category'){
    const counts=d.category_counts||{},needle=$('pickerSearch').value.trim().toLowerCase();
    const onlyHas=!!state.onlyHasBooks;
    const num=id=>counts[id]||0;
    const badge=n=>`<span class="cat-count${n?'':' zero'}">${n}</span>`;
    let html='';
    for(const g of d.category_tree||[]){
      const parentHit=[g.name,g.zh||''].join(' ').toLowerCase().includes(needle);
      // Search both the original English name and the Chinese label, at both
      // parent and child level. A parent match keeps all of its children.
      const kids=(g.children||[]).filter(c=>!needle||parentHit||
        [c.name,c.zh||''].join(' ').toLowerCase().includes(needle));
      const parentCount=num(g.id);
      const shownKids=onlyHas?kids.filter(c=>num(c.id)>0):kids;
      // "Only books with books" can empty a whole group; skip it entirely.
      if(!shownKids.length)continue;
      if(onlyHas&&!parentCount)continue;
      const base=onlyHas?shownKids:(g.children||[]);
      const picked=base.filter(c=>state.draftCats.has(String(c.id))).length;
      const full=base.length>0&&picked===base.length;
      const on=state.draftCats.has(String(g.id))||full;
      const indet=!on&&picked>0;
      const zh=g.zh?`${esc(g.zh)} · `:'';
      const pcls=`cat-parent${parentCount?'':' cat-empty'}`;
      const ptitle=parentCount?'':' title="本次没有抓到该类别的书"';
      html+=`<div class="cat-group${parentCount?' has-books':''}"><label class="${pcls}"${ptitle}><input type="checkbox" data-cat="${g.id}" data-indet="${indet?1:0}" ${on?'checked':''}>${zh}${esc(g.name)} ${badge(parentCount)}</label><div class="cat-kids">`;
      for(const c of shownKids){
        const ck=state.draftCats.has(String(c.id));
        const czh=c.zh?`${esc(c.zh)} · `:'';
        const n=num(c.id);
        const cls=['cat-child'];
        if(c.virtual)cls.push('cat-virtual');
        if(!n)cls.push('cat-empty');
        const mark=c.virtual?' <span class="hint">待补全</span>':'';
        const ctitle=n?'':' title="本次没有抓到该类别的书"';
        html+=`<label class="${cls.join(' ')}"${ctitle}><input type="checkbox" data-cat="${esc(c.id)}" ${ck?'checked':''}>${czh}${esc(c.name)} ${badge(n)}${mark}</label>`;
      }
      html+='</div></div>';
    }
    $('pickerBody').innerHTML=html||'<div class="hint">没有匹配的分类</div>';
    $('pickerBody').querySelectorAll('.cat-parent input').forEach(cb=>{
      if(cb.dataset.indet==='1')cb.indeterminate=true;
    });
    $('pickerBody').querySelectorAll('input[data-cat]').forEach(cb=>cb.onchange=()=>{
      const id=cb.dataset.cat;
      // The input lives inside <label class="cat-parent">; checking the input's
      // own class never matches. Use closest() so a parent really toggles its
      // whole subtree instead of being reverted by syncCatParents().
      if(cb.closest('.cat-parent')){
        cb.indeterminate=false;
        cb.closest('.cat-group').querySelectorAll('.cat-child input').forEach(k=>{
          k.checked=cb.checked;
          if(cb.checked)state.draftCats.add(k.dataset.cat);else state.draftCats.delete(k.dataset.cat);
        });
        if(cb.checked)state.draftCats.add(id);else state.draftCats.delete(id);
      }else{
        if(cb.checked)state.draftCats.add(id);else state.draftCats.delete(id);
        if(!$('pickerSearch').value.trim())syncCatParents();
      }
      updatePickerLabels();
    });
  }else{
    const items=kind==='format'?(d.formats||[]):(d.languages||[]);
    const set=kind==='format'?state.draftFmts:state.draftLangs;
    $('pickerBody').innerHTML=items.map(x=>`<label class="lang-chip ${set.has(x)?'on':''}"><input type="checkbox" data-val="${esc(x)}" ${set.has(x)?'checked':''}>${esc(x)}</label>`).join('')||'<div class="hint">暂无可选项</div>';
    $('pickerBody').querySelectorAll('input[data-val]').forEach(cb=>cb.onchange=()=>{
      const v=cb.dataset.val;
      if(cb.checked)set.add(v);else set.delete(v);
      cb.parentElement.classList.toggle('on',cb.checked);updatePickerLabels();
    });
  }
}
$('formatBtn').onclick=()=>openPicker('format');
$('langBtn').onclick=()=>openPicker('language');
$('catBtn').onclick=()=>openPicker('category');
$('pickerSearch').oninput=renderPicker;
$('pickerOnlyHas').onchange=()=>{state.onlyHasBooks=$('pickerOnlyHas').checked;renderPicker()};
$('pickerDone').onclick=$('pickerClose').onclick=()=>{$('pickerModal').hidden=true};
$('pickerModal').onclick=e=>{if(e.target===$('pickerModal'))$('pickerModal').hidden=true};
$('pickerAll').onclick=()=>{
  if(state.pickerKind==='category'){
    document.querySelectorAll('#pickerBody input[data-cat]').forEach(cb=>{cb.checked=true;cb.indeterminate=false;state.draftCats.add(cb.dataset.cat)});
    if(!$('pickerSearch').value.trim())syncCatParents();
  }else{
    const set=state.pickerKind==='format'?state.draftFmts:state.draftLangs;
    document.querySelectorAll('#pickerBody input[data-val]').forEach(cb=>{cb.checked=true;set.add(cb.dataset.val);cb.parentElement.classList.add('on')});
  }
  updatePickerLabels();
};
$('pickerNone').onclick=()=>{
  if(state.pickerKind==='category')state.draftCats.clear();
  else if(state.pickerKind==='format')state.draftFmts.clear();
  else state.draftLangs.clear();
  renderPicker();updatePickerLabels();
};
function applySearch(){
  state.applied={sort:$('sort').value,fmt:[...state.draftFmts].join(','),language:[...state.draftLangs].join(','),category:[...state.draftCats].join(','),keyword:$('keyword').value.trim()};
  state.page=1;load();
}
$('searchBtn').onclick=applySearch;
$('keyword').onkeydown=e=>{if(e.key==='Enter')applySearch()};
$('resetBtn').onclick=()=>{
  $('sort').value='added';$('keyword').value='';
  state.draftFmts.clear();state.draftLangs.clear();state.draftCats.clear();
  state.applied={sort:'added',fmt:'',language:'',category:'',keyword:''};
  state.page=1;updatePickerLabels();load();
};
async function startRefresh(){
  if(state.refreshing)return;
  state.refreshing=true;
  state.switchNotice='';   // the address-side switch notice is now satisfied
  const b=$('refreshBtn');b.disabled=true;b.textContent='检查中…';
  try{await api('/api/refresh?force=1',{method:'POST'})}catch(e){}
  await pollRefresh();
}
async function pollRefresh(){
  if(state.refreshTimer)return;
  const tick=async()=>{
    let s;
    try{s=await api('/api/refresh/status')}catch(e){return false}
    if(s.state==='running'){
      const secs=Math.max(1,Math.round(Date.now()/1000-(s.started_at||Date.now()/1000)));
      $('loadingStrip').hidden=false;
      $('loadingStrip').textContent=`正在检查新书（已用 ${secs} 秒），期间列表保持可用，完成后自动刷新…`;
      return true;
    }
    if(state.refreshTimer){clearInterval(state.refreshTimer);state.refreshTimer=null}
    $('loadingStrip').hidden=true;
    state.refreshing=false;
    const b=$('refreshBtn');b.disabled=false;b.textContent='检查新书';
    if(s.state==='done'||s.state==='failed'){
      // Re-read: the digest was just rewritten (or the last good one was kept).
      // renderAll paints the failure notice from d.refresh, so it survives later
      // reloads instead of being appended once and then wiped.
      state.zhDone=false;
      await load();
    }
    return false;
  };
  if(await tick())state.refreshTimer=setInterval(tick,1000);
}
$('refreshBtn').onclick=startRefresh;
// 中文 500 is a shortcut inside 全站最新, not a third peer view: the data
// channel stays `zh`, but the top tab keeps 全站最新 highlighted and the chip
// in the filter row shows the active subset.
function applyViewMode(mode){
  if(mode===state.mode)return;
  state.mode=mode;
  state.detailOpen.clear();
  document.querySelectorAll('#viewTabs .view-tab').forEach(x=>{
    const on=x.dataset.mode===(mode==='zh'?'all':mode);
    x.classList.toggle('on',on);
    x.classList.toggle('ghost',!on);
  });
  $('zhQuick').classList.toggle('on',mode==='zh');
  // v1.4: the new-books stream reads the WHOLE library, so language/category
  // filters stay valid there. The two legacy views use narrow pools where a
  // leftover filter would silently return zero books, so only those clear.
  if(mode!=='new'){
    state.draftLangs.clear();state.draftCats.clear();
    state.applied.language='';state.applied.category='';
  }
  state.page=1;state.zhDone=false;state.subcatDone=false;
  updatePickerLabels();
  if(mode==='zh')renderZhStrip({state:'running',total:0,done:0,zh_total:0,requests:0});
  load(false,mode==='new'?'正在加载新书流…':mode==='zh'?'正在整理中文书单…':'正在加载全站书单…');
}
$('viewTabs').addEventListener('click',e=>{
  const b=e.target.closest('button[data-mode]');
  if(b)applyViewMode(b.dataset.mode);
});
$('zhQuick').onclick=()=>applyViewMode(state.mode==='zh'?'all':'zh');
// Batch-row operations. Delegated on #books because its innerHTML is rebuilt
// on every load(). 「翻过的页标记已逛」uses the LAST book on the current page,
// so it advances each touched batch to exactly that position; 「整批收起」
// only touches the batch whose header was clicked. Neither ever deletes a book.
$('books').addEventListener('click',async e=>{
  const b=e.target.closest('button[data-window]');
  if(!b)return;
  const a=state.applied;
  const filtered=!!(a.fmt||a.language||a.category||a.keyword);
  let url='';
  if(b.dataset.window==='mark'){
    const items=(state.view&&state.view.items)||[];
    const last=items.length?items[items.length-1]:null;
    const uid=last?(last.book_uid||last.book_key||''):'';
    if(!uid)return;
    url='/api/window/mark-seen?uid='+encodeURIComponent(uid)+'&filtered='+(filtered?'1':'0');
  }else if(b.dataset.window==='dismiss'){
    url='/api/window/dismiss-batch?ts='+encodeURIComponent(b.dataset.ts||'0');
  }else return;
  b.disabled=true;
  try{
    const r=await api(url,{method:'POST'});
    if(r&&r.ok===false&&r.reason==='filtered'){
      alert('当前有筛选，不能按页标记已逛（会连带标记没看到的书）。请清空筛选，或点「整批收起」。');
      return;
    }
    state.detailOpen.clear();state.page=1;
    await load(false,'正在更新这一批…');
  }finally{b.disabled=false}
});
$('zhStrip').addEventListener('click',async e=>{
  const b=e.target.closest('button[data-zh]');
  if(!b)return;
  b.disabled=true;
  if(b.dataset.zh==='cancel')await api('/api/zh/cancel',{method:'POST'});
  else await api('/api/zh/start',{method:'POST'});
  renderZhStrip(await api('/api/zh/status'));
  pollZh();
});

/* ---------- v1.4.1: address book (pool / manual / list pages) ---------- */
function abOrigin(d,o){
  if(o==='manual')return {text:'手动',cls:'origin manual'};
  if(o==='deleted')return {text:'来自已删除列表页',cls:'origin deleted'};
  const s=((d&&d.sources)||[]).find(x=>x.id===o);
  return {text:'来自 '+((s&&s.title)||'列表页'),cls:'origin'};
}
function fmtWhen(ts){return ts?new Date(ts*1000).toLocaleString('zh-CN',{hour12:false}):'从未更新'}
function probeState(p){
  if(!p)return {text:'未检测',cls:'badge'};
  if(p.ok)return {text:'正常',cls:'ok'};
  // Reachable, but the site wants a browser check. Amber, not red: the address
  // is usable (a book link lands in the browser, which passes the check).
  // The label must answer "does this work", not name the mechanism.
  if(p.challenge)return {text:'可用（需浏览器验证）',cls:'warn'};
  return {text:(p.note||'失败'),cls:'bad'};
}
function setMsg(id,text,bad){
  const el=$(id);if(!el)return;
  el.textContent=text||'';
  el.className='addr-msg'+(bad?' bad':'');
}
function abSummary(d){
  if(d.state==='EMPTY')return '还没有任何地址';
  const bits=[`共 ${d.total_configured} 个地址`,`可用 ${d.available_count}`];
  if(d.unknown_count)bits.push(`未检测 ${d.unknown_count}`);
  if(d.unavailable_count)bits.push(`不可用 ${d.unavailable_count}`);
  return bits.join(' · ');
}
async function switchTo(url,btn){
  if(btn){btn.disabled=true;btn.textContent='切换中…'}
  $('currentState').textContent='切换中…';$('currentState').className='badge badge busy';
  const r=await api('/api/select',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});
  if(r&&r.ok===false){
    alert(r.error||'切换失败');
    if(btn){btn.disabled=false;btn.textContent='切换到该地址'}
    return;
  }
  // Close the dialog and bring the address row back into view: the re-check
  // notice sits right under it, so the new address and the next action read
  // as one block.
  $('switchModal').hidden=true;
  window.scrollTo({top:0,behavior:'smooth'});
  // v1.3: switching mirrors changes ONLY the outbound links. Never force a
  // re-fetch here (force=1 would rebuild the digest and hit the site).
  state.switchNotice=url;
  await load(false,'地址已切换');
}
function renderAddressBook(d){
  if(!d)return;
  const ab=d.address_book||d;
  $('addrSummary').textContent=abSummary(ab);
  $('poolCount').textContent=ab.total_configured?`（${ab.total_configured}）`:'';
  const results=(state.allTask&&state.allTask.results)||[];
  const cur=ab.selected||'';
  // Current first, then usable, then never-checked, then dead -- the old
  // dialog sorted the same way and users scan from the top.
  const rank=row=>{
    if(row.url===cur)return 0;
    if(!row.probe)return 2;
    return (row.probe.ok||row.probe.challenge)?1:3;
  };
  const merged=[...(ab.merged||[])].sort((a,b)=>rank(a)-rank(b));
  $('poolList').innerHTML=merged.length?merged.map(row=>{
    const p=row.probe,st=probeState(p),isCur=row.url===cur;
    const pending=!!(state.allTask&&state.allTask.state==='running'&&(state.allTaskUrls||[]).includes(row.url)&&!results.some(r=>r.url===row.url));
    const origins=(row.origins||[]).map(o=>{const l=abOrigin(ab,o);return `<span class="${l.cls}">${esc(l.text)}</span>`}).join(' ');
    return `<div class="addr ${isCur?'current-row':''}">
      ${isCur?'<span class="tag">当前</span>':''}
      <span class="url">${esc(row.url)}</span>
      <span>${origins}</span>
      <span class="${pending?'badge busy':st.cls}">${esc(pending?'检查中…':st.text)}</span>
      <span class="hint" style="margin:0">${p&&p.latency_ms!=null?p.latency_ms+'ms':''}</span>
      <button class="ghost mini" data-go="${esc(row.url)}" ${isCur?'disabled':''}>切换到该地址</button>
      <button class="ghost mini" data-del-url="${esc(row.url)}">删除</button>
    </div>`;
  }).join(''):'<div class="hint">地址池为空。在上面「添加地址」里填一个站点地址，或添加地址列表页。</div>';

  // One line, no repetition of the list: every address it yielded is already
  // in the pool above, with its origin labelled. Users only need to know
  // whether a list page exists at all, for the "更新全部列表页" button above.
  const srcs=ab.sources||[];
  const lastSrc=srcs.map(s=>s.last_checked_at||0).sort((a,b)=>b-a)[0];
  $('srcLine').textContent=srcs.length
    ? `已添加 ${srcs.length} 个列表页，上次读取 ${fmtWhen(lastSrc)}。它们只是来源，解析出的地址都在上面的地址池里。`
    : '还没有添加列表页。';

  $('poolList').querySelectorAll('button[data-go]').forEach(b=>b.onclick=()=>switchTo(b.dataset.go,b));
  $('poolList').querySelectorAll('button[data-del-url]').forEach(b=>b.onclick=async()=>{
    const url=b.dataset.delUrl;
    const row=(state.view&&state.view.address_book&&state.view.address_book.merged||[]).find(m=>m.url===url);
    const fromSource=!!(row&&(row.origins||[]).some(o=>o!=='manual'&&o!=='deleted'));
    // Say what will happen, not just "are you sure": a list page still listing
    // this address will bring it back on the next update, and that must not
    // look like the delete silently failed.
    const tail=fromSource?'\n\n注意：仍有列表页列出该地址，下次更新该列表页时它会被重新加入。':'';
    if(!confirm(`从地址池删除 ${url}？${tail}`))return;
    b.disabled=true;
    const r=await api('/api/address/remove',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url})});
    if(!(r&&r.ok)){alert((r&&r.error)||'删除失败');return}
    // Keep the statement visible after the dialog redraws: a row that comes
    // back on the next update must not look like the delete was ignored.
    // Phrased as "if the page still lists it" -- we cannot know what the page
    // holds until the next fetch, only that some list page used to give it.
    const flash=$('allCheckStatus');
    if(flash){
      flash.textContent=(r.from_sources&&r.from_sources.length)
        ? `已删除 ${url}。下次更新相关列表页时，若页面仍列出该地址，它会重新加入。`
        : `已删除 ${url}。`;
    }
    await reloadAll();
    // Deleting the last address leaves nothing to switch between; keeping the
    // dialog open strands the user in an empty list. Close it and let the
    // first-run card explain what to do next.
    const after=state.view&&state.view.address_book;
    if(after&&after.total_configured===0)$('switchModal').hidden=true;
  });
}
function renderAddrTip(d){
  const ab=(d&&d.address_book)||{};
  const el=$('addrTip');
  const sel=ab.selected||'';
  const selOk=((ab.merged)||[]).some(m=>m.url===sel&&m.probe&&(m.probe.ok||m.probe.challenge));
  // A check is running: "尚未检查" would contradict the spinner right above.
  if(state.currentTask&&ab.state==='UNKNOWN'){
    el.textContent='正在检查连通性…';
    el.hidden=false;
    el.className='addr-tip';
    return;
  }
  let html='',bad=false;
  // Text only. Every action here already has a button in the address row just
  // above (切换地址 / 检查当前网址); repeating them in the notice made the user
  // pick between two identical doors.
  if(ab.state==='UNKNOWN'){
    html='尚未检查地址可用性。点上面的「检查当前网址」即可，只需几秒。';
  }else if(ab.state==='NONE_AVAILABLE'){
    bad=true;
    html='<b>当前没有可用地址。</b>请检查网络，或点「切换地址」换一个地址。';
  }else if(ab.state==='SINGLE_AVAILABLE'&&!selOk){
    const only=(ab.available||[])[0]||'';
    html=`仅发现 1 个可用地址${only?'（'+esc(only)+'）':''}，当前地址不可用。点「切换地址」换成它。`;
  }else if(ab.state==='MULTI_AVAILABLE'&&!selOk){
    html=`发现 ${ab.available_count} 个可用地址，当前地址不可用。点「切换地址」挑一个。`;
  }
  el.innerHTML=html;
  el.hidden=!html;
  el.className='addr-tip'+(bad?' bad':'');
}
function renderOnboard(d){
  const on=!!(d&&d.address_book&&d.address_book.show_onboarding);
  $('onboard').hidden=!on;
  $('bookArea').hidden=on;
  // Filters over an empty list are just something else to read; the first-run
  // card is the only thing worth attention.
  $('filterPanel').hidden=on;
  // The card already owns "add an address". Keeping the address row visible
  // would offer two more entrances (切换地址 / 检查当前网址) to an action the
  // card performs, and both point at an address that does not exist yet.
  $('addrPanel').hidden=on;
  $('metaPanel').hidden=on;
  // A configured list page can still yield nothing (its layout changed, or
  // every address it gave was deleted). Silence there would look like the app
  // forgot them, so say it plainly on the same card.
  const srcCount=((d&&d.address_book&&d.address_book.sources)||[]).length;
  const note=$('obSrcNote');
  if(note){
    note.hidden=!(on&&srcCount);
    if(on&&srcCount){
      note.textContent=`已添加 ${srcCount} 个地址列表页，但当前没有可用地址。可能是页面结构变了，或其中地址已被删除——把地址重新粘贴一次即可重新读取。`;
    }
  }
}
async function reloadAll(){
  await load(false);
  if(!$('switchModal').hidden&&state.view)renderAddressBook(state.view);
}
async function load(force=false,busyText=''){
  // The HTML ships with a visible loading strip for the very first request;
  // reuse it instead of stacking a second busy token.
  const showBusy=force||!state.view||!!busyText;
  if(showBusy){
    if(state.firstLoad)state.firstLoad=false;else state.busyCount++;
    setBusy(true,busyText||(force?'正在检查新书，请稍候…':'正在加载书单，请稍候…'));
  }
  try{
    const qs=params();if(force)qs.set('force','1');
    const d=await api('/api/view?'+qs);state.view=d;
    normalizeDraftCats();
    if(!state.currentTask){
      const cur=(d.probes||[]).find(p=>p.url===d.selected),st=stateOf(cur);
      $('currentUrl').textContent=d.selected||'尚未配置地址 · 请点「切换地址」添加';
      $('currentUrl').href=d.selected||'#';
      if(!d.selected){$('currentUrl').removeAttribute('target');$('currentUrl').removeAttribute('rel');}
      else{$('currentUrl').setAttribute('target','_blank');$('currentUrl').setAttribute('rel','noopener');}
      // No address yet: an "未检测" badge next to "not configured" is pure noise
      // for a first-time user, so the badge only exists once there is a target.
      $('currentState').hidden=!d.selected;
      $('currentState').textContent=d.selected?st.label:'';
      $('currentState').className='badge '+(st.cls==='badge'?'':st.cls);
      $('currentLatency').textContent=(d.selected&&cur&&cur.latency_ms!=null)?cur.latency_ms+'ms':'';
    }
    if(!$('proxy').value)$('proxy').value=d.proxy||'';
    // v1.3 stats: only the book list currently on screen. Four numbers, no
    // cumulative library totals, no "未跳转". The 中文 view does NOT repeat
    // the Chinese count (it IS the Chinese count).
    const covered=d.category_covered||0;
    const head=d.view==='new'
      ? `新书流 ${d.total} 本（${(d.window&&d.window.batches)||0} 批）`
      : d.view==='zh'
        ? `中文 ${d.total} 本（覆盖 ${covered} 类）`
        : `共 ${d.total} 本（覆盖 ${covered} 类） · 中文 ${d.zh_total||0} 本`;
    $('stats').textContent=`${head} · 新收录 ${d.ingested_new_total||0} 本 · 已跳转 ${d.clicked_total} 本`;
    $('newCount').textContent=d.view==='new'?`(${d.total})`:'';
    $('windowBatchInfo').textContent=d.view==='new'
      ? `未逛 ${d.total} 本 · ${(d.window&&d.window.batches)||0} 批 · 首次收录那批是站点当前书架，不是今天新上架；不想逐页翻可点批次头「这批不看了」 · 已逛只影响对应批次，书不删`
      : '';
    renderCoverage(d);
    renderFetched(d);
    renderLinkNotice(d);
    renderAddrTip(d);
    renderOnboard(d);
    updateViewHint();
    renderCatchup(d);
    if(d.zh_task)renderZhStrip(d.zh_task);
    // NOTE: read `partial` from the response, not from an undeclared local.
    // A ReferenceError here used to abort load() before the table was
    // redrawn, leaving the previous (all-language) rows on screen while the
    // stats line already said 中文 N 本. Only the zh view reached this line,
    // so the all view (and its language filter) looked fine.
    const zhTask=d.zh_task||{},zhMeta=d.zh||{};
    if(d.view==='zh'&&(zhTask.state==='running'||zhMeta.partial))pollZh();
    // A refresh started in another tab (or before a page reload) must keep
    // showing its progress strip instead of looking like nothing happened.
    if(d.refresh&&d.refresh.state==='running'){state.refreshing=true;$('refreshBtn').disabled=true;$('refreshBtn').textContent='检查中…';pollRefresh()}
    const sub=d.subcat||{state:'idle'};
    renderSubcatStrip(sub);
    if(sub.state==='running'){state.subcatDone=false;pollSubcat()}
    const rowParts=[];
    let lastBatch=null;
    const segs=new Map(((d.window&&d.window.segments)||[]).map(s=>[String(s.ts),s]));
    const av=state.applied;
    const filtered=!!(av.fmt||av.language||av.category||av.keyword);
    for(const b of d.items){
      const ts=b.first_seen_at||0;
      if(d.view==='new'&&ts&&ts!==lastBatch){
        const s=segs.get(String(ts))||{total:0,seen:0,remaining:0};
        const top=lastBatch===null;
        const label=top?'新一轮':'上一轮没逛完';
        const markBtn=top
          ? `<button class="ghost mini" data-window="mark" ${filtered?'disabled title="有筛选时禁用：会连带标记未看到的书；请清空筛选或用整批收起"':''}>翻过的页标记已逛</button>`
          : '';
        rowParts.push(`<tr class="batch-row"><td colspan="6"><div class="batch-head">
          <span><b>${label}</b> · 本地收录于 ${fmtTime(ts)}（${relTime(ts)}） · 共 ${s.total} 本 · 已逛 ${s.seen} 本 · <em>未逛 ${s.remaining} 本</em>${filtered?' <span class="hint">（有筛选，页级标记已禁用）</span>':''}</span>
          <span class="batch-ops"><button class="ghost mini" data-window="dismiss" data-ts="${ts}">这批不看了</button>${markBtn}</span>
        </div></td></tr>`);
        lastBatch=ts;
      }
      const uid=esc(b.book_uid||b.book_key||'');
      rowParts.push(`<tr>
      <td><div class="book-cell">${b.cover?`<img class="cover" src="${esc(b.cover)}" data-full="${esc(b.cover||b.cover_large||'')}" data-uid="${uid}" loading="lazy" title="点击展开本地试读书卡" onerror="this.style.display='none'">`:''}<div style="min-width:0"><div class="book-title"><span class="tag status-tag ${b.clicked?'seen':''}">${b.clicked?'已跳转':'未跳转'}</span>${b.is_new?`<span class="tag new" title="最近 ${d.ingested_badge_hours||24} 小时内首次收录到本地">新</span>`:''}<a class="book-open" href="#" data-uid="${uid}">${esc(b.title)}</a></div><div class="hint">${esc((b.authors||[]).join(', '))}</div></div></div></td>
      <td>${b.display_category_zh?`${esc(b.display_category_zh)}<div class="hint">${esc(b.display_category)}</div>`:esc(b.category)}</td><td><span class="${fmtClass(b.format)}">${esc(b.format||'-')}</span></td><td>${esc(b.size||'-')}</td><td>${esc(b.language||'-')}</td><td>${b.year||''}</td></tr>`);
      if(state.detailOpen.has(b.book_uid||b.book_key||''))rowParts.push(detailRow(b));
    }
    const rowHtml=rowParts.join('');
    // An empty page with no explanation looks like data loss. Say why it is
    // empty instead of silently rendering zero rows.
    const emptyMsg=d.view==='new'
      ? ((d.errors||[]).length?'本次没有取到书，见上方提示；可点「检查新书」或稍后再试。':`暂无新书，上次抓取 ${d.fetched_at?fmtTime(d.fetched_at):'—'}；点「检查新书」看看有没有新上架。`)
      : ((d.errors||[]).length?'本次没有取到书，见上方提示；可点「重新抓取全站」或稍后再试。':'当前筛选条件下没有书。');
    $('books').innerHTML=rowHtml||`<tr class="skeleton"><td colspan="6">${emptyMsg}</td></tr>`;
    document.querySelectorAll('#books a.book-open').forEach(a=>a.addEventListener('click',e=>{
      e.preventDefault();toggleDetail(a.dataset.uid);
    }));
    document.querySelectorAll('#books img.cover').forEach(img=>img.onclick=e=>{
      e.preventDefault();e.stopPropagation();
      if(img.dataset.uid)toggleDetail(img.dataset.uid);
      else {$('lightboxImg').src=img.src||img.dataset.full||'';$('lightbox').hidden=false}
    });
    document.querySelectorAll('#books img.cover-large').forEach(img=>img.onclick=e=>{
      e.preventDefault();e.stopPropagation();
      $('lightboxImg').src=img.src||img.dataset.full||'';$('lightbox').hidden=false;
    });
    $('page').textContent=`第 ${d.page} / ${d.pages} 页，共 ${d.total} 本`;
    const errors=d.errors||[],notes=d.notes||[];
    let statusHtml='';
    if(errors.length){
      // One-line summary by default. The per-class error strings (often 27
      // identical throttle messages) live in a collapsible, scrollable box.
      // For a stale fallback the first line is the actionable cause, so it is
      // always shown; the remaining detail is collapsible.
      const lead=d.stale
        ? esc(errors[0])
        : (d.total>0
          ? `部分分类抓取失败（${errors.length} 项），下方显示其余 ${d.total} 本`
          : `抓取失败（${errors.length} 项）`);
      const extra=d.stale?errors.slice(1):errors;
      const n=extra.length+notes.length;
      const detail=(extra.length?`<ul>${extra.map(e=>`<li>${esc(e)}</li>`).join('')}</ul>`:'')
        +(notes.length?`<div class="note">${notes.map(x=>`<div>${esc(x)}</div>`).join('')}</div>`:'');
      statusHtml=`<div class="errbox"><div class="errhead"><span>${lead}</span>`
        +(n?`<button class="link" id="errToggle" data-n="${n}">${state.errOpen?'收起详情':'展开详情'}（${n}）</button>`:'')
        +`<button class="mini" id="retryBtn">重新抓取全站（会更新新书流）</button></div>`
        +(n?`<div class="errdetail" id="errDetail"${state.errOpen?'':' hidden'}>${detail}</div>`:'')
        +`</div>`;
    }else if(notes.length){
      statusHtml=`<div class="warn">${esc(notes.join('；'))}</div>`;
    }
    $('status').innerHTML=statusHtml;
    const toggle=$('errToggle');
    if(toggle)toggle.onclick=()=>{
      state.errOpen=!state.errOpen;
      $('errDetail').hidden=!state.errOpen;
      toggle.textContent=(state.errOpen?'收起详情':'展开详情')+`（${toggle.dataset.n}）`;
    };
    if(errors.length)$('retryBtn').onclick=()=>{
      // Retry runs in the background too: the existing list stays visible.
      if(state.refreshing)return;
      startRefresh();
    };
    // 检查新书 的失败单独渲染：此时的 d.errors 还停留在上一次成功抓取的快照上，
    // 不加这段就只剩一个「没变化」的列表，用户不知道刚才那次检查失败了。
    const rf=d.refresh||{};
    if(rf.state==='failed'){
      const msg=(rf.errors&&rf.errors[0])||'未知原因';
      // Verification is already automatic; a failed check just needs a retry,
      // not a second permission click the user has to understand first.
      $('status').innerHTML+=`<div class="warn">检查新书失败：${esc(msg)}<br>下方仍是上一次成功抓取的结果。<button class="ghost mini" data-retry-refresh>重试检查</button></div>`;
      const again=$('status').querySelector('button[data-retry-refresh]');
      if(again)again.onclick=()=>{again.disabled=true;again.textContent='正在重试…';startRefresh()};
    }
    if(rf.state==='done'&&rf.new_books>0){
      $('status').innerHTML+=`<div class="note">本次新收录 ${rf.new_books} 本。首次收录是一个批次的站点当前书架，不是今天新上架；不想逐页翻可以在新书流的批次头点「整批收起」，书不会删。</div>`;
    }
    if(sub.state==='running'&&state.applied.category){
      $('status').innerHTML+='<br><span class="warn">分类信息补全中，按小类筛选的结果可能不完整；完成后自动刷新。</span>';
    }
    renderSelectedCats();
    if(!$('switchModal').hidden)renderAddressBook(d);
    updatePickerLabels();
  }finally{
    if(showBusy){
      state.busyCount=Math.max(0,state.busyCount-1);
      if(state.busyCount===0)setBusy(false);
    }
  }
}
$('lightbox').onclick=()=>{$('lightbox').hidden=true;$('lightboxImg').src=''};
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
      $('allCheckStatus').textContent=s.state==='running'?`检查中 ${s.results.length}/${s.total}`:s.state==='done'?`检查完成 ${s.results.length}/${s.total}`:'检查已取消';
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
  const id=await startCheck([url],'current');state.currentTask=id;await pollTask(id,'current');
};
$('cancelCheck').onclick=async()=>{
  if(!state.currentTask)return;
  await api('/api/check/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task_id:state.currentTask})});
};
$('switchBtn').onclick=()=>{$('switchModal').hidden=false;renderAddressBook(state.view)};
$('switchClose').onclick=()=>{$('switchModal').hidden=true};
$('switchModal').onclick=e=>{if(e.target===$('switchModal'))$('switchModal').hidden=true};
$('checkAll').onclick=async()=>{
  const pool=(state.view&&state.view.pool)||[];
  if(!pool.length){setMsg('allCheckStatus','地址池为空，没有可检查的地址');return}
  const id=await startCheck(pool,'all');
  state.allTask={state:'running',results:[],total:pool.length};state.allTaskUrls=pool;
  $('allCheckStatus').textContent=`检查中 0/${pool.length}`;
  renderAddressBook(state.view);
  await pollTask(id,'all');
};
$('updateAll').onclick=async()=>{
  const b=$('updateAll'),chk=$('checkAll');
  const total=((state.view&&state.view.address_book&&state.view.address_book.sources)||[]).length;
  if(!total){setMsg('sourceMsg','还没有添加地址列表页');return}
  b.disabled=true;chk.disabled=true;b.textContent='更新中…';
  try{
    const r=await api('/api/sources/check',{method:'POST'});
    const list=(r&&r.results)||[];
    const ok=list.filter(x=>x.ok).length;
    const added=list.reduce((n,x)=>n+((x.added||[]).length),0);
    setMsg('sourceMsg',`已更新 ${ok}/${list.length} 个列表页，新增 ${added} 个地址`,ok!==list.length);
    await reloadAll();
  }finally{
    b.disabled=false;chk.disabled=false;b.textContent='更新全部列表页';
  }
};
$('manualAdd').onclick=async()=>{
  const urls=$('manualInput').value.split('\n').map(s=>s.trim()).filter(Boolean);
  if(!urls.length){setMsg('manualMsg','请先粘贴至少一个地址',true);return}
  const r=await api('/api/address',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls})});
  if(!r.ok){setMsg('manualMsg',r.error||'添加失败',true);return}
  let msg=`已添加 ${r.added.length} 个`;
  if(r.duplicates.length)msg+=`，重复 ${r.duplicates.length} 个已跳过`;
  if(r.invalid.length)msg+=`，无效 ${r.invalid.length} 个：${r.invalid.join('、')}`;
  setMsg('manualMsg',msg,!!r.invalid.length);
  $('manualInput').value='';
  await reloadAll();
};
// Add list pages and read them once. Reading costs one HTTP fetch per page and
// takes seconds; without a disabled button and a status line the dialog looks
// frozen, the user clicks again, and "nothing happened" is the only impression.
async function addListPages(inputId,btnId,btnLabel,msgId){
  const urls=$(inputId).value.split('\n').map(s=>s.trim()).filter(Boolean);
  if(!urls.length){setMsg(msgId,'请先粘贴至少一个列表页地址',true);return}
  const btn=$(btnId);btn.disabled=true;btn.textContent='读取中…';
  setMsg(msgId,'正在读取列表页，请稍候…');
  try{
    const r=await api('/api/sources',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls})});
    if(!r||r.ok===false){setMsg(msgId,(r&&r.error)||'添加失败',true);return}
    const added=r.added||[],dupes=r.duplicates||[],invalid=r.invalid||[];
    // A page that is already configured is re-read instead of silently ignored:
    // pasting it again is the user asking "read it again".
    const ids=[...added.map(s=>s.id),...dupes];
    if(!ids.length){
      setMsg(msgId,`没有可读取的列表页；无效 ${invalid.length} 个：${invalid.join('、')}`,true);
      return;
    }
    let found=0,newOnes=0,gone=0;const errs=[];
    for(const id of ids){
      const u=await api('/api/sources/'+encodeURIComponent(id)+'/update',{method:'POST'});
      if(u&&u.ok){found+=u.found;newOnes+=(u.added||[]).length;gone+=(u.removed||[]).length}
      else errs.push((u&&u.error)||'读取失败');
    }
    let msg=`读取 ${ids.length-errs.length}/${ids.length} 个列表页，发现 ${found} 个地址`;
    if(newOnes)msg+=`，其中 ${newOnes} 个是新的`;
    if(gone)msg+=`，${gone} 个已从页面移除`;
    if(dupes.length)msg+=`（${dupes.length} 个此前已存在，已重新读取）`;
    if(invalid.length)msg+=`；无效：${invalid.join('、')}`;
    if(errs.length)msg+=`；${errs.length} 个读取失败：${errs[0]}`;
    setMsg(msgId,msg,errs.length>0||invalid.length>0);
    $(inputId).value='';
    await reloadAll();
  }finally{btn.disabled=false;btn.textContent=btnLabel}
}
$('sourceAdd').onclick=()=>addListPages('sourceInput','sourceAdd','添加并更新','sourceMsg');
$('obSaveAddr').onclick=async()=>{
  const urls=$('obUrls').value.split('\n').map(s=>s.trim()).filter(Boolean);
  if(!urls.length){setMsg('obAddrMsg','请先粘贴至少一个地址',true);return}
  const b=$('obSaveAddr');b.disabled=true;b.textContent='添加中…';
  try{
    const r=await api('/api/address',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({urls})});
    if(!r.ok){setMsg('obAddrMsg',r.error||'添加失败',true);return}
    let msg=`已添加 ${r.added.length} 个`;
    if(r.duplicates.length)msg+=`，重复 ${r.duplicates.length} 个`;
    if(r.invalid.length)msg+=`，无效 ${r.invalid.length} 个：${r.invalid.join('、')}`;
    setMsg('obAddrMsg',msg,!!r.invalid.length);
    $('obUrls').value='';
    if(!r.added.length)return;
    // Adding never probes: a check costs a request per address, and re-running
    // one the user just ran wastes time. The list marks them 未检测 and the
    // address row offers 「检查连通性」 when they actually want it.
    await reloadAll();
  }finally{
    b.disabled=false;
    b.textContent='添加';
  }
};
$('obSaveSources').onclick=()=>addListPages('obSources','obSaveSources','添加并更新','obSrcMsg');
// Settings must show the stored values, not an empty box the user is afraid to
// touch: opening the dialog reads the current proxy and permission.
async function loadSettings(){
  const s=await api('/api/settings');
  if(!s)return;
  $('proxy').value=s.proxy||'';
  $('allowPow').checked=!!s.allow_pow;
}
$('settingsBtn').onclick=async()=>{$('settingsModal').hidden=false;await loadSettings()};
$('settingsClose').onclick=()=>{$('settingsModal').hidden=true};
$('allowPow').onchange=async()=>{
  const on=$('allowPow').checked;
  await api('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({allow_pow:on})});
};
$('settingsModal').onclick=e=>{if(e.target===$('settingsModal'))$('settingsModal').hidden=true};
$('doctor').onclick=async()=>{
  $('diagBody').hidden=false;$('diagBody').textContent='正在诊断，请稍候…';
  const r=await api('/api/doctor',{method:'POST'});$('diagBody').textContent=r.text;
};
$('saveProxy').onclick=async()=>{await api('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({proxy:$('proxy').value.trim()})});await load()};
$('prev').onclick=()=>{state.page=Math.max(1,state.page-1);load();window.scrollTo({top:0,behavior:'smooth'})};
$('next').onclick=()=>{state.page++;load();window.scrollTo({top:0,behavior:'smooth'})};
window.addEventListener('scroll',()=>{$('toTop').hidden=window.scrollY<200});
$('toTop').onclick=()=>window.scrollTo({top:0,behavior:'smooth'});
load();
</script></body></html>"""


def _discover_info() -> dict | None:
    """Public summary only. Never expose the configured source URLs to the UI.

    Sources are an implementation detail that may change; the panel only needs
    the result of the last fetch (counts and time).
    """
    raw = store.get_meta("discover_info")
    if not raw:
        return None
    try:
        info = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return {k: info.get(k) for k in ("checked_at", "found", "added")}


def _payload_urls(url: str, urls: list[str]) -> list[str]:
    """Merge the single-address and batch fields, drop blanks, keep order."""
    values: list[str] = []
    if url and url.strip():
        values.append(url.strip())
    for item in urls or []:
        text = str(item or "").strip()
        if text:
            values.append(text)
    return values


def _address_book(cfg: dict, probes: list[dict]) -> dict:
    data = addrbook.summarize(cfg, probes)
    data["selected"] = cfg.get("selected", "")
    return data


def _ensure_selected(cfg: dict) -> None:
    """Give the very first address the "current" role.

    This is not auto-switching: nothing was selected before, and leaving the
    header at "no address configured" right after the user pasted one reads as
    "my address was not saved". Switching between several addresses still obeys
    ``auto_switch``.
    """
    if cfg.get("selected"):
        return
    urls = addrbook.merged_urls(cfg)
    if not urls:
        return
    # Prefer something already known to work. The common way to get here is
    # deleting the active address, and re-pointing at whatever happens to be
    # first in the list can land on a dead mirror the user just removed.
    probes = {p["url"]: p for p in store.list_probes()}
    usable = [
        url for url in urls
        if (probes.get(url) or {}).get("ok") or (probes.get(url) or {}).get("challenge")
    ]
    cfg["selected"] = (usable or urls)[0]



def _repair_selected(cfg: dict) -> None:
    """Keep ``selected`` inside the pool.

    Default is to clear it (the panel then says "no current address" instead of
    silently pointing at something that no longer exists). Only an explicit
    ``auto_switch`` moves to another address, and then only to one that was
    actually probed as reachable.
    """
    urls = addrbook.merged_urls(cfg)
    if (cfg.get("selected") or "") in urls:
        return
    cfg["selected"] = ""
    if not cfg.get("auto_switch") or not urls:
        return
    probes = {p["url"]: p for p in store.list_probes()}
    for url in urls:
        if (probes.get(url) or {}).get("ok"):
            cfg["selected"] = url
            return



DOC_URL = "https://gitee.com/roshason/starebook/blob/master/docs/address-sources.md"


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    # Show the current mirror immediately, before the first (potentially slow)
    # book-list request resolves.
    selected = html.escape(str(load_config().get("selected", "")), quote=True)
    # Public release ships no default address: make the empty state actionable
    # instead of showing a blank link.
    text = selected or "尚未配置地址 · 请点「切换地址」添加"
    return HTMLResponse(
        HTML.replace("__SELECTED_HREF__", selected or "#")
            .replace("__SELECTED_TEXT__", text)
            .replace("__DOC_URL__", DOC_URL)
    )


@app.get("/api/view")
def view(
    sort: str = "added",
    fmt: str = "",
    language: str = "",
    category: str = "",
    keyword: str = "",
    page: int = 1,
    force: bool = False,
    mode: str = "new",
) -> dict:
    cfg = load_config()
    zh_mode = mode == "zh"
    new_mode = mode == "new"
    if new_mode:
        # v1.4 default view. Local-only: reads the `books` table + cached
        # snapshot, never calls build_digest (which could fire 40 requests).
        books = service.query_new_books(
            cfg, sort, fmt, language, category, keyword, False, page,
        )
        max_books = int(cfg.get("max_books", 2000))
    elif zh_mode:
        books = service.query_zh_books(
            cfg, sort, fmt, language, category, keyword, False, page, force
        )
        max_books = int(cfg.get("zh_max_books", 500))
    else:
        books = service.query_books(
            cfg, sort, fmt, language, category, keyword, False, page, force
        )
        max_books = int(cfg.get("max_books", 2000))
    probes = store.list_probes()
    last_check = (
        datetime.fromtimestamp(max(p["checked_at"] for p in probes)).strftime("%H:%M:%S")
        if probes
        else ""
    )
    if new_mode:
        # No network on first paint: do NOT kick off a subcategory backfill
        # (it opens detail pages) and do NOT rebuild the digest.
        zh_status = zh_channel.status()
        subcat_status = subcat.status()
    else:
        # Kick off (or join) the incremental subcategory backfill for the pool
        # the user is actually looking at. build_digest hits the cache written
        # by the query above, so this adds no requests.
        home = service.build_digest(cfg)
        if zh_mode:
            pool = service.zh_pool(cfg).get("books", [])
            zh_status = zh_channel.ensure_started(home, cfg)
        else:
            pool = home.get("books", [])
            zh_status = zh_channel.status()
        subcat_status = subcat.ensure_started(pool, cfg) if pool else subcat.status()
    book = _address_book(cfg, probes)
    # First-run guidance only when there is genuinely nothing to browse: no
    # address to switch to and no books on screen. A leftover list page that
    # yields nothing is not a "configured" state -- showing an empty table then
    # reads as "all my books vanished".
    book["show_onboarding"] = book["total_configured"] == 0 and not books.get("total")
    return {
        **books,
        # Last 检查新书 outcome. Carried in the view so the failure notice is
        # re-rendered from data: appending it once in the poll loop meant any
        # later reload silently erased the only explanation and its fix button.
        "refresh": service.refresh_status(),
        "view": "new" if new_mode else ("zh" if zh_mode else "all"),
        "subcat": subcat_status,
        # ``zh`` is the POOL metadata (complete / class_count / paging_requests)
        # produced by the query; ``zh_task`` is the background job status. They
        # must stay separate or the task status would overwrite the metadata.
        "zh": books.get("zh", {}),
        "zh_task": zh_status,
        "catchup": books.get("catchup") or window.plan_catchup(cfg),
        "catchup_task": catchup.status(),
        "selected": cfg["selected"],
        # Kept for older clients: now the merged pool (manual + list pages).
        "pool": [row["url"] for row in book["merged"]],
        "address_book": book,
        "probes": probes,
        "proxy": cfg.get("proxy", ""),
        "discover_info": _discover_info(),
        "last_check": last_check,
        "refresh": service.refresh_status(),
        "max_books": max_books,
        "zh_max_books": int(cfg.get("zh_max_books", 500)),
    }


@app.post("/api/check/start")
def check_start(payload: CheckStartPayload) -> dict:
    cfg = load_config()
    urls = payload.urls or [cfg["selected"]]
    # Checking must never silently change the address (or the user's filters).
    return {"task_id": checker.start(urls, auto_switch=False)}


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


@app.get("/api/settings")
def read_settings() -> dict:
    cfg = load_config()
    return {
        "proxy": cfg.get("proxy", ""),
        "allow_pow": bool(cfg.get("allow_pow", True)),
    }


@app.post("/api/config")
def update_config(payload: ProxyPayload) -> dict:
    cfg = load_config()
    if payload.proxy is not None:
        cfg["proxy"] = payload.proxy.strip()
    if payload.allow_pow is not None:
        cfg["allow_pow"] = bool(payload.allow_pow)
        # A site's answer is cached per session; drop it so the next request
        # re-evaluates with the new permission instead of replaying the old
        # refusal.
        from . import session as shared_session
        shared_session.invalidate()
    save_config(cfg)
    return {"ok": True, "allow_pow": bool(cfg.get("allow_pow", True))}


@app.post("/api/discover")
def discover() -> dict:
    """Update every list page once (the old "get the latest addresses" button)."""
    cfg = load_config()
    detail = addresses.discover_detail(cfg)
    info = detail.get("info", {})
    return {
        "ok": True,
        "added": detail.get("added", []),
        "info": {k: info.get(k) for k in ("checked_at", "found", "added")},
    }


@app.get("/api/address-book")
def address_book() -> dict:
    """Address-only view, so the switch dialog can refresh without the book list."""
    cfg = load_config()
    return {
        "ok": True,
        "address_book": _address_book(cfg, store.list_probes()),
        "discover_info": _discover_info(),
    }


@app.post("/api/address")
def add_address(payload: AddressPayload) -> dict:
    cfg = load_config()
    urls = _payload_urls(payload.url, payload.urls)
    if not urls:
        return {"ok": False, "error": "没有可添加的地址", "added": [],
                "duplicates": [], "invalid": []}
    outcome = addrbook.add_manual(cfg, urls)
    if outcome["added"]:
        _ensure_selected(cfg)
        save_config(cfg)
    return {"ok": True, **outcome}


@app.post("/api/address/remove")
def remove_address(payload: UrlPayload) -> dict:
    """Delete an address from the pool, whichever origin provided it.

    The button lives on a pool row, so "delete" must mean the row disappears --
    keeping a list-page claim alive would make the row come back on the next
    update and the delete look broken. ``/api/address/remove-manual`` keeps the
    narrower "drop only my manual claim" semantics for callers that want it.
    """
    cfg = load_config()
    try:
        outcome = addrbook.remove_address(cfg, payload.url)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if outcome.get("ok"):
        # Clear a dangling selection first, then give the pool a current
        # address again: deleting the active row must not leave the page
        # pointing at nothing while other addresses remain.
        _repair_selected(cfg)
        _ensure_selected(cfg)
        save_config(cfg)
    return outcome


@app.post("/api/address/remove-manual")
def remove_manual_address(payload: UrlPayload) -> dict:
    cfg = load_config()
    try:
        outcome = addrbook.remove_manual(cfg, payload.url)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if outcome["removed"]:
        _repair_selected(cfg)
        save_config(cfg)
    return {"ok": True, **outcome}


@app.post("/api/sources")
def add_sources(payload: AddressPayload) -> dict:
    cfg = load_config()
    urls = _payload_urls(payload.url, payload.urls)
    if not urls:
        return {"ok": False, "error": "没有可添加的列表页", "added": [],
                "duplicates": [], "invalid": []}
    outcome = addrbook.add_sources(cfg, urls)
    if outcome["added"]:
        save_config(cfg)
    return {"ok": True, **outcome}


@app.patch("/api/sources/{sid}")
def patch_source(sid: str, payload: SourcePatchPayload) -> dict:
    cfg = load_config()
    outcome = addrbook.patch_source(cfg, sid, payload.url, payload.title)
    if outcome["ok"]:
        save_config(cfg)
    return outcome


@app.delete("/api/sources/{sid}")
def delete_source(sid: str) -> dict:
    cfg = load_config()
    outcome = addrbook.delete_source(cfg, sid)
    if outcome["ok"]:
        _repair_selected(cfg)
        save_config(cfg)
    return outcome


@app.post("/api/sources/{sid}/update")
def update_source(sid: str) -> dict:
    """Fetch one list page and reconcile it. Failure keeps every address."""
    cfg = load_config()
    source = addrbook.find_source(cfg, sid)
    if source is None:
        return {"ok": False, "error": "列表页不存在", "found": 0, "added": [],
                "removed": [], "kept": 0}
    fetched = addresses.fetch_list(source["url"], cfg)
    outcome = addrbook.apply_update(cfg, sid, fetched)
    _repair_selected(cfg)
    _ensure_selected(cfg)
    save_config(cfg)
    return outcome


@app.post("/api/sources/check")
def update_all_sources() -> dict:
    """Sequential on purpose: a handful of pages must not become a burst."""
    cfg = load_config()
    results = []
    for source in list(cfg.get("sources", [])):
        fetched = addresses.fetch_list(source["url"], cfg)
        outcome = addrbook.apply_update(cfg, source["id"], fetched)
        results.append({"id": source["id"], **outcome})
    _repair_selected(cfg)
    _ensure_selected(cfg)
    save_config(cfg)
    return {"ok": True, "results": results}


@app.post("/api/select")
def select_address(payload: UrlPayload) -> dict:
    """Switch the outbound link domain only.

    v1.3: books, categories, first-seen badges, clicked state and the fetch
    timestamp are objective/local facts. None of them may change here, and no
    cache is invalidated (the digest and Chinese pool caches are mirror-
    independent). Each book's URL is resolved from its own per-domain refs at
    render time instead.
    """
    cfg = load_config()
    try:
        url = normalize_url(payload.url)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    # v1.4.1: only an address in the pool can become the current one. Without
    # this, a stale UI could point the whole panel at a removed address.
    if url not in addrbook.merged_urls(cfg):
        return {"ok": False, "error": "该地址不在地址池中，请先添加"}
    cfg["selected"] = url
    save_config(cfg)
    return {"ok": True}


@app.get("/api/subcat/status")
def subcat_status() -> dict:
    return subcat.status()


@app.post("/api/subcat/cancel")
def subcat_cancel() -> dict:
    return {"ok": subcat.cancel()}


@app.post("/api/subcat/start")
def subcat_start() -> dict:
    cfg = load_config()
    digest = service.build_digest(cfg)
    return subcat.ensure_started(digest.get("books", []), cfg, manual=True)


@app.get("/api/zh/status")
def zh_status() -> dict:
    return zh_channel.status()


@app.post("/api/zh/cancel")
def zh_cancel() -> dict:
    return {"ok": zh_channel.cancel()}


@app.post("/api/zh/start")
def zh_start() -> dict:
    """Manual restart: ignore the cache and page again from scratch."""
    cfg = load_config()
    return zh_channel.ensure_started(service.build_digest(cfg), cfg, manual=True)


@app.post("/api/click")
def click(payload: KeyPayload) -> dict:
    key = payload.book_uid or payload.book_key
    if key:
        store.mark_clicked(key)
    return {"ok": True}


@app.post("/api/refresh")
def refresh() -> dict:
    """Start a forced rebuild in the background and return immediately.

    Previously this blocked for the whole 40-request fetch, so the panel showed
    an empty table and the user could only wait. Now the current list stays
    usable while the refresh runs; the UI polls /api/refresh/status.
    """
    return {"ok": True, **service.start_refresh(load_config())}


@app.get("/api/refresh/status")
def refresh_status() -> dict:
    return service.refresh_status()


# --- v1.4: window consumption + explicit L2 catch-up ----------------------

@app.post("/api/window/mark-seen")
def window_mark_seen(uid: str = "", filtered: bool = False) -> dict:
    """「翻过的页标记已逛」: advance per-batch watermarks, never delete a book."""
    return window.mark_seen(uid, filtered)


@app.post("/api/window/dismiss-batch")
def window_dismiss_batch(ts: float = 0.0) -> dict:
    """「整批收起」: mark one whole batch as browsed, never delete a book."""
    return window.dismiss_batch(ts)


@app.get("/api/catchup/plan")
def catchup_plan() -> dict:
    return window.plan_catchup(load_config())


@app.get("/api/catchup/status")
def catchup_status() -> dict:
    return catchup.status()


@app.post("/api/catchup/start")
def catchup_start() -> dict:
    """Only this endpoint is allowed to send extra catch-up requests."""
    return catchup.start(load_config())


@app.post("/api/catchup/cancel")
def catchup_cancel() -> dict:
    return {"ok": catchup.cancel()}
