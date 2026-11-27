# zlib-compass

零登录的 Z-Library 地址与最新书单指南针。

**只做三件事**：管理可用地址并测速、聚合官方分类页的“最新添加”书单、给跳转过的书打本地标签。
**不下载书籍、不存 Cookie、不触碰免费账号每天 10 个下载额度。**

## 安装

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## 使用

```bash
# 启动本地面板（默认 http://127.0.0.1:8765）
python -m zlib_compass serve --port 8765

# 一键检查所有地址的连通性与速度（只访问首页，不消耗额度）
python -m zlib_compass check

# 从公开地址列表自动发现新候选地址
python -m zlib_compass discover

# 强制刷新最新书单缓存
python -m zlib_compass refresh

# 页面结构适配自检：打印分类数和解析出的前 3 本书
python -m zlib_compass probe
```

数据与配置存放在 `~/.config/zlib-compass/`（`config.json`、`state.db`），不会进入 Git。

## 机制说明

- **地址测速**：只 GET 首页，校验 HTTP 200 与页面特征，记录耗时；不访问 `/book/` 或任何下载接口，因此不会消耗下载额度。全部分支并发检测，默认自动切到最快可用地址。
- **浏览器验证页**：站点有 JS 校验，工具使用 `curl_cffi` 模拟 Chrome TLS 指纹；若仍返回验证页会明确标记“需本机复查”，不会误判为可用。
- **地址自动更新**：从 `config.json` 中配置的公开列表抓取候选域名，去重入池，再逐个测速。列表可在配置中增删。
- **最新书单**：读取当前地址的 `/categories`，并发抓各分类 `?order=date` 首页，按官方顺序合并、去重，本地最多展示 100 本，20 本/页。
- **排序口径**：`最新添加` 保持源站 `order=date` 的卡片顺序；`出版时间` 使用源站书籍卡片显示的年份字段。
- **筛选与标签**：格式、书名关键词、语言、分类四维本地筛选；“已跳转”标签以 `/book/<hash>/...` 中的 hash 为 key，换域名后仍有效。
- **缓存**：页面 30 分钟、聚合结果 1 分钟；面板“刷新数据”强制重抓。

## 合规边界

本项目仅聚合公开页面的元数据并提供跳转，不破解额度、不绕过付费墙、不下载或分发任何版权文件。使用者应遵守当地法律与源站条款。

## 测试

```bash
pytest -q
```
