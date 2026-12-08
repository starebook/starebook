## 这个 PR 做了什么

<!-- 一句话说明；一个 PR 只做一件事 -->

关联 issue：#

## 为什么

<!-- 说明动机。涉及产品边界的改动，请先确认已开 issue 讨论过 -->

## 怎么验证

```bash
.venv/bin/python -m pytest -q --basetemp=/tmp/starebook-pytest
python3 scripts/check_embedded_js.py
```

实际结果：<!-- passed / failed 数量，以及你额外做的冒烟验证 -->

## 提交前检查

- [ ] 没有引入真实站点地址、镜像域名清单、Cookie / 令牌 / 密钥（列表页链接只允许出现在 `docs/address-sources.md`）
- [ ] 没有提交 `config.json` / `state.db` / `.venv/` / 本机绝对路径
- [ ] 公开版默认配置未被改动：`selected` / `pool` / `sources` 仍为空，`auto_switch` / `allow_pow` 仍为 `false`
- [ ] 未引入遥测、账户体系、下载能力或后台静默抓取
- [ ] 行为变更已补测试；状态类接口至少一条走真实 HTTP 往返
- [ ] 改了 `web.py` 的内嵌 HTML/JS，已跑 JS 校验并重启 uvicorn 验证
- [ ] 对外文档（README / README.en.md / 配置说明）已同步
- [ ] 涉及真实数据时只用副本，未动真实库

行为准则见 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)，安全问题的报告方式见 [SECURITY.md](SECURITY.md)。
