# 参与贡献

欢迎提 issue 和 PR。开工前请先花一分钟看清边界——这个项目的价值有一半来自「不做什么」。

## 产品边界（不接受改变定位的提案）

盯书机是一枚**指南针**：只做发现、指向刚上架的书，本地优先、零登录、不下载图书文件、不碰账号与每日下载额度。

以下内容目前**不在计划内**，PR 前请先开 issue 讨论，避免白做：

- 个人书库管理、收藏夹、账户体系、多租户在线服务 / SaaS
- 下载或托管图书文件、抓详情页正文、全文检索
- 累计大书单、承诺「缺席期一本不少」的完整回溯
- 多数据源聚合、自创跨站关联规则
- 内置站点地址、内置地址发现源、默认开启浏览器挑战自动求解（`allow_pow`）
- 任何遥测、设备指纹、联网激活、后台静默抓取

产品不替用户定义「什么是新」；涉及阈值的改动请给出连续 / 线性模型或实测依据，不要拍脑袋定硬阈值。

## 开发环境

需要 Python 3.10+。

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

**提交前必须全部通过：**

```bash
.venv/bin/python -m pytest -q --basetemp=/tmp/starebook-pytest
python3 scripts/check_embedded_js.py
```

- 测试必须用 `.venv/bin/python`（系统 python3 没有 pytest），并带 `--basetemp` 指向 `/tmp`。
- `web.py` 里的 HTML/JS 是**模块常量**，pytest 全绿也测不出 JS 语法错，必须单独跑上面的 JS 校验。改完还需**重启 uvicorn** 才会在浏览器生效。
- 涉及状态接口（如 `status()`）的改动，至少要有一条走 `TestClient` 真实 HTTP 往返的用例——直接调 Python 函数测不出 FastAPI 序列化问题。
- 验证真实数据时**一律用副本**，不要动 `state.db`；不要把数据库、配置或抓到的页面样本提交进仓库。

## 仓库里不能出现的东西

- 真实站点地址、镜像域名清单
- 地址发现源链接：**只允许**出现在 [`docs/address-sources.md`](docs/address-sources.md)（由维护者人工核实后更新）；issue、PR、代码、默认配置里仍然不允许
- Cookie、会话令牌、API key、密码、私钥
- 你的 `config.json` / `state.db` / `.venv/` / 任何本机绝对路径

`.gitignore` 已覆盖常见项，但提交前请自己再 `git diff` 看一遍。**历史是不可撤销的**，一旦 push 到公开仓库就删不干净了。

## PR 流程

1. 先开 issue 说清动机，尤其是涉及产品边界的改动。
2. 一个 PR 只做一件事，附上跑了哪些命令、结果如何。
3. 改了行为就补测试；改了对外文档（README / 配置说明 / 命令）就同步中英文。
4. `master` 是已发布主线，功能改动走 feature 分支；合并与打 tag 由维护者统一执行。

## 语言与许可

中文为主要沟通语言，英文文档 `README.en.md` 尽量同步。提交即表示你同意代码按 [MIT](LICENSE) 许可分发。

行为准则见 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)，安全问题的报告方式见 [SECURITY.md](SECURITY.md)。
