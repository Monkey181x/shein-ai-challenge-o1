# 选品审核 Copilot（M3 冻结终版 · `m2-light-pair-p85-v1`）

在仓库根目录运行，需 Python 3.9 或以上（仅标准库、零构建、零外部 CDN、零浏览器持久化存储）。Web 服务只监听 IPv4 回环 `127.0.0.1`。

---

## 1. 零密钥离线启动、验签与 CLI（< 1 分钟）

```sh
# 1) 验证仓库内置固化证据链（copilot/data/evidence_chain.jsonl，28/25 交互、10/7 双向推翻）
python3 copilot/cli.py --verify

# 2) 查看双进度计数器与 28 案高冲突队列统计
python3 copilot/cli.py --status

# 3) 运行全链路离线自检（双协议、401 脱敏、20s/5s 超时、证据防篡改与重启续审）
python3 copilot/cli.py --self-check

# 4) 离线导出 28 案高冲突盲审队列（stdout 纯 JSON，stderr 输出双进度）
python3 copilot/cli.py --replay --priority-only

# 5) 离线零密钥启动 Web UI（默认载入 copilot/data/replay_bundle.json）
python3 copilot/server.py --port 8765 --offline

# 6) 可选：挂载本地官方数据目录（审后按需内存查看原始行，关闭即清空）
python3 copilot/server.py --port 8765 --data-dir data --offline
```

浏览器访问 `http://127.0.0.1:8765/`。顶部实时展示双进度计数器：
- `已达成 live_human_api 交互：28 / 25`（严格只统计真实在线 API 交互）
- `已达成追问推翻闭环：10 / 7`（正向打捞 `驳回→放行` **5** ｜ 反向拦截 `放行→驳回` **5**）

---

## 2. 固化证据链与本机原始目录交叉校验

`copilot/cli.py --verify` 同时支持单文件打包证据链与目录双账本（`audit.jsonl` + `evidence.jsonl`），均逐行重算 SHA-256 哈希链、宏观引用与 A/B 效用一致性：

```sh
# 校验仓库内置固化证据链（默认等价于 --log-dir copilot/data/evidence_chain.jsonl）
python3 copilot/cli.py --verify --log-dir copilot/data/evidence_chain.jsonl

# 校验本机原始实采日志目录（仅本机私有 data/ 存在时）
python3 copilot/cli.py --verify --log-dir data/copilot/m3_live_buyer

# 校验独立归档的 40/40 分歧机制全覆盖目录（mode="mechanism_replay_40"）
python3 copilot/cli.py --verify --log-dir data/logs/m3_mechanism_40
```

---

## 3. 在线实采服务启动方式（按需注入临时环境变量，无落盘密钥）

```sh
zsh -fc 'unsetopt xtrace verbose; source ~/.zshrc >/dev/null 2>&1; export OPENAI_API_KEY="$DASHSCOPE_API_KEY" OPENAI_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1" OPENAI_MODEL="qwen-plus" OPENAI_API_MODE="chat_completions"; exec .venv39/bin/python copilot/server.py --port 8765 --data-dir data --bundle replay_bundle_v1.json --log-dir data/copilot/m3_live_buyer --run-kind buyer --freeze-record data/copilot/m2_freeze.json'
```

---

## 4. 附M 完整交付索引

- 一页产品说明：[docs/copilot_one_pager.md](../docs/copilot_one_pager.md)
- 实采与 H2/机制覆盖证据索引：[docs/evidence_index.md](../docs/evidence_index.md)
- AI 使用与数据合规声明：[docs/ai_compliance_declaration.md](../docs/ai_compliance_declaration.md)
- 过程记录与双定量证伪：[docs/process_and_falsified_hypotheses.md](../docs/process_and_falsified_hypotheses.md)
- 兼容索引与 H2 冻结前评估协议：[docs/附M/README.md](../docs/附M/README.md)
