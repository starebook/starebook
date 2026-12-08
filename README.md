# 盯书机 · StareBook

> `Stare` 取「盯着新书上架」，不是 Star，也不是电子书阅读器。

**不丢新书的本地新书发现工具。** 它是一枚「指南针」：只负责发现和指向刚上架的书，不管理个人书库、不需要账号、不下载图书文件。

数据全部留在你自己的机器上。默认视图「新书流」是纯本地的——关掉网络也能打开，见过的书不会丢。

English version: [README.en.md](README.en.md)

---

## 它做什么 / 不做什么

| 做 | 不做 |
|---|---|
| 从你配置的站点公开分类页读取**书目元数据** | 不下载、不托管任何图书文件 |
| 记住本地见过的每一本书，按批次呈现「没逛过的新书」 | 不做累计书单、不做个人书库管理 |
| 本地书卡试读（标题 / 封面 / 分类 / 出版社 / 作者） | 不抓详情页正文、不做全文检索 |
| 点击书名跳到你配置站点的对应页面 | 不代替你登录、不碰账号与每日下载额度 |
| 固定请求预算、限速、缓存、显式补漏 | 不后台静默抓取、不做多租户在线服务 |

与「搜一本书并下载」的工具不同，这里回答的是：**「自从上次打开，又有哪些新书是我没逛过的？」**

## 安装

需要 Python 3.10+。

```bash
pipx install starebook        # 推荐：独立环境，命令直接进 PATH
# 没有 pipx 就先装它：python3 -m pip install --user pipx && pipx ensurepath
```

或者直接装进当前 Python（没装 pipx 时用这个）：

```bash
python3 -m pip install --user starebook     # Windows：py -m pip install --user starebook
```

启动：

```bash
starebook serve
```

启动成功后会自动打开 `http://127.0.0.1:8765`；**如果没有自动打开，复制终端里显示的地址**即可。
换端口用 `starebook serve --port 9000`；不想自动开浏览器，加 `--no-open`。

服务只监听本机回环地址，不要直接暴露到公网。

## 首次配置（重要）

**公开版不内置任何站点地址，也不内置地址发现源。** 用哪个站点、是否使用，完全由你决定并自行确认你有权访问。

首次打开会直接看到引导卡片，两条路任选：

1. **我有站点地址**——一行一个粘贴，点「保存并检查」，会立即做一次连通性检查；
2. **我有地址列表页**——粘贴列表页 URL，点「添加并更新」，盯书机从页面正文里提取站点地址。去哪找列表页见 [`docs/address-sources.md`](docs/address-sources.md)（第三方页面，手动参考，不会自动请求）。

也可以直接在数据目录里放一份 `config.json`（格式见 [`config.example.json`](config.example.json)），填好 `selected` 与 `pool`。

地址池 = 手动地址 ∪ 各列表页发现的地址，去重后都能切换：

- 删除列表页**不会**删掉它发现的地址，地址会保留为「来自已删除列表页」；
- 列表页更新按页面最新结果对账，**请求失败时一条地址都不删**；
- 首页按「可用地址数 0 / 1 / 多个」给不同提示；没检测过的地址不会被说成「全部失效」。

`config.json` 的位置：

- 新装用户：`~/.config/starebook/config.json`
- 从旧版升级、且 `~/.config/zlib-compass/state.db` 已存在：继续用旧目录，**数据原地不动**
- 显式指定：`STAREBOOK_HOME` 或旧变量 `ZLIB_COMPASS_HOME` 环境变量优先

`state.db` 是唯一的书库文件，**不要删**。备份就是复制这个文件。

常用命令：`serve` 启动面板、`check` 测速、`doctor` 网络诊断、`probe` 解析自检、`refresh` 强制刷新缓存。完整列表见 `starebook --help`。

## 核心机制

- **新书流（默认视图）**：窗口取本地书库中 `first_seen_at >= 启用前最后一次抓取批次` 的书，按 `first_seen_at DESC, global_id DESC, year DESC` 排序，**不按数量截断**。首屏不联网。
- **按批水位「不丢新书」**：`window_seen_v1` 按批次时间戳分别记录已逛本数，新批次独立记账，绝不会被旧批次的水位吞掉。「翻过的页标记已逛」与「整批收起」都不删书；已逛的书仍可在「全站最新」「中文 500」里查到。
- **试读零请求**：书卡直接展开本地元数据（标题 / 封面 / 分类 / 出版社 / 作者）并给出出站链接，不抓取详情页。
- **检查新书 = 真增量**：固定 **40 个请求**覆盖 39 个一级大类首页，只追加新 uid，不清中文池缓存；按钮旁显示上次抓取时间，由你决定值不值得再跑一轮。
- **L2 补漏**：按大类实测更新频次自适应分配翻页深度，且必须你显式点「开始补漏」才发额外请求，遇已收录 uid / 空页 / 限流自然停。不承诺「缺席期一本不少」。
- **链接按域名保存**：同一本书在不同镜像的 hash 不同，`refs` 按域名存原生链接。**切换地址不会改写已存链接**（硬拼域名会 302 跳首页），书卡逐本标注「出站链接来自 X · 当前地址 Y」；要让链接变成新地址，只能在新地址下再跑一次「检查新书」。

## 配置要点

完整默认值见 [`config.example.json`](config.example.json)；用户 `config.json` 里的值覆盖默认值，升级不会移除你已配置的地址。

| 键 | 默认 | 说明 |
|---|---|---|
| `selected` / `pool` | `""` / `[]` | 站点地址与候选池。公开版留空，由使用者填写 |
| `sources` | `[]` | 地址发现源（如自行维护的公开列表）。默认不启用自动发现 |
| `auto_switch` | `false` | 是否自动切换地址 |
| `allow_pow` | `false` | **浏览器挑战（Anubis PoW）自动求解，默认关闭**。开启后工具才会解析挑战并写入站点下发的会话令牌；是否开启由你自行判断并承担 |
| `workers` / `timeout` / `cache_minutes` | `6` / `15` / `30` | 并发、超时、缓存时长 |
| `proxy` / `use_env_proxy` | `""` / `false` | 代理设置 |

关于 Cookie：工具**不保存登录态、不读取浏览器 Cookie、没有账号字段**。唯一可能出现的 Cookie 是站点发给所有访客的浏览器验证令牌，且仅在 `allow_pow = true` 时于进程内会话使用，不落盘。

> 老用户注意：从 v1.4 升级后，若你原先依赖自动通过站点验证，需要在 `config.json` 里显式加 `"allow_pow": true` 才会恢复该行为。

## 合规边界

- 本项目是**非官方**的个人工具，与 Z-Library、zlib 压缩库及任何镜像站**均无关联**；名称与标识仅用于指代本项目。
- 仓库**不含图书文件、不提供下载**，只读取公开页面的书目元数据；不访问登录与下载接口。
- 公开版**默认不内置任何站点地址、不自动发现地址、不自动求解浏览器验证**，把「是否接入、如何接入」的决定完全交给使用者。
- 请自行确认你有权访问所配置的站点，遵守适用的法律、站点条款与 `robots.txt`，并尊重源站的请求预算。固定 40 请求、限速、缓存与显式补漏是本项目的工程取向，不是对规避访问控制的授权或鼓励。
- 本项目按「原样」提供，作者不对任何误用承担责任。若收到权利人投诉，维护者可能下架或改名。

## FAQ

**打开后一本书都没有？** 新装用户尚未配置地址、也没有本地书库，这是预期的。先按「首次配置」添加地址并跑一次「检查新书」。从旧版升级的用户，本地书一本不会少。

**切换地址后，每本书的链接还是旧域名？** 这是设计边界，不是 bug：不同镜像对同一本书的 hash 不同。地址旁会提示「切换地址后请重新检查新书」；在新地址下跑一次「检查新书」才会采集该域名的原生链接。

**会不会偷偷上报我的书单？** 不会。没有遥测、没有设备指纹、没有联网激活；书库、配置与网络环境都留在本地。

**会做成在线服务 / SaaS 吗？** 当前不会。中心化抓取与这个产品的「本地优先」承诺相悖。

**数据在哪、怎么备份？** `state.db` 与 `config.json`，路径见「首次配置」。升级或改名都不会搬动它。

## 从源码运行

只给开发和调试用。日常使用请按上面的「安装」，不需要 clone 仓库。

```bash
git clone https://gitee.com/roshason/starebook.git   # 主仓（Gitee）
# 或 GitHub 镜像：git clone https://github.com/starebook/starebook.git
cd starebook
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt      # 开发用 requirements-dev.txt
.venv/bin/python -m starebook serve --port 8765
```

> macOS 只有 `python3`、没有 `python` 命令；这里统一写 `.venv/bin/python`，无需激活虚拟环境，任何终端窗口都能跑。Windows 对应 `.venv\Scripts\python`。

## 开发

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q --basetemp=/tmp/starebook-pytest
python3 scripts/check_embedded_js.py
```

CI（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）跑同一组单测与内嵌 JS 语法检查。

> `web.py` 里的 HTML/JS 是模块常量，**改完必须重启 uvicorn**，浏览器刷新不会加载新代码。

版本摘要见 [CHANGELOG.md](CHANGELOG.md)。v1.0–v1.4 的完整开发日志作为项目存档另行保留、不随公开仓库分发；**git 历史里仍可追溯旧项目名与早期测试用过的站点地址**（公开版当前代码与配置已不含任何真实地址）。

## 参与贡献

- 提 PR 前先读 [CONTRIBUTING.md](CONTRIBUTING.md)：含产品边界、提交前必须跑的检查、以及「仓库里不能出现的东西」。
- 安全问题请按 [SECURITY.md](SECURITY.md) 走**私密渠道**，不要在公开 issue 里贴细节。
- 讨论规范见 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 主仓在 Gitee（`roshason/starebook`），GitHub 上的 `starebook/starebook` 是单向镜像；issue 与 PR 请提到主仓。

## 许可证

[MIT](LICENSE) © 2026 roshason and StareBook contributors。
