# AI 使用与数据合规声明（附M 交付件）

> **参赛队伍**：`Monkey`（1 人全栈）  
> **适用范围**：主赛题 O1 离线算法工程（`predict.py` / `src/o1/`）与附M 选品审核 Copilot（`copilot/`）及全部报告/证据链产物。

---

## 1. AI 工具、模型与开源依赖清单

| 类别 | 名称与版本 | 用途与边界 | 来源 / 协议 | 费用与实测用量 |
|---|---|---|---|---|
| **在线推理 LLM** | 阿里云百炼 `qwen-plus`（OpenAI 兼容 `chat_completions`） | ① 附M Copilot 28 案实时追问核验建议（仅传 4 枚举标签）；② H2 200 样本独立脱敏盲测 | 阿里云百炼 API | 实采 28 案 29 次调用合计 **`2,831 tokens`**；H2 200 案有效调用合计 **`130,124 tokens`**（另含首轮校验重试及联调探针约 `206 tokens`）；个人百炼额度按量计费，折合约人民币 0.1–0.5 元量级 |
| **研发编程助手** | Codex（GPT 系列）、Antigravity（Gemini 系列） | 方案讨论、特征与模型工程脚手架、测试/净室脚本编写、文档排版核校（主赛题推理期零调用） | 开发者订阅额度 | 个人订阅额度内使用 |
| **演示视频配音工具** | 阿里云百炼 `qwen-audio-3.1-tts-plus` | 用于 M4 演示视频 14 镜旁白合成（约 1,130 字，主赛题与附M 系统零调用） | 阿里云百炼 API | 14 镜旁白合成约 1,130 字，个人百炼额度按量计费 |
| **主赛题 6 白名单开源库** | `numpy 1.26.4`、`pandas 2.2.3`、`scipy 1.13.1`、`scikit-learn 1.5.2`、`lightgbm 4.5.0`、`xgboost 2.1.4`（Python `3.9.6`） | 主赛题离线训练与推理（单核确定性、无外网） | BSD / MIT / Apache-2.0 | 免费开源 |
| **附M 运行时** | Python `3.9.6` 标准库 + 原生 HTML/CSS/JS | Copilot 服务端、CLI 与 Web UI（零第三方包、零 CDN） | PSF License | 免费开源 |

---

## 2. 零泄漏与零密钥安全边界（P0-4）

1. **主赛题完全离线隔离**：`predict.py` 与 `src/o1/`（17 个 `.py` 文件，单文件 ≤ 233 行）不含任何网络请求、LLM 调用、外部权重或动态 `hash()`，已在 macOS `sandbox-exec` 断网只读沙箱中完成 7 次串行核验（`workers=1`）。
2. **零官方原表与零预测文件入库**：`.gitignore` 强制排除 `/data/`、`/dist/`、`*.csv`、`*.zip`、模型二进制与 `.env*`。仓库内公开的 `copilot/data/replay_bundle.json` 与 `copilot/data/evidence_chain.jsonl` 均已通过自动化正则扫描（`copilot.macro.IDENTIFIER` + 密钥/PII 规则），**零命中**以下敏感信息：
   - 真实 `item_id`（`H-数字`）、`shop_id`（`S数字`）、`supplier_id`（`G数字`）；
   - 官方 CSV 原表文本行与 `attr_vals` 原文；
   - 任何 API Key（`sk-*`、`DASHSCOPE_API_KEY`、`OPENAI_API_KEY`、`Bearer` 令牌）；
   - 任何真实姓名、手机号、学号、邮箱账号。
3. **LLM 外发字段白名单**：
   - Copilot 在线追问仅向百炼接口发送固定提示词与 **4 个枚举分箱字段**（`main_cate`、`style_theme`、`season_scene`、`region`），**不外发**用户自由追问原文、真实 ID、商品标题/属性或历史真值；数值反事实计算与 A/B 裁决均在本地确定性完成。
   - H2 200 样本盲测仅传入脱敏分箱业务画像、合规宏观摘录与官方不对称代价矩阵，**不传真值 `tier`、不传 `human_verdict`、不传 `light-pair-p85` 得分或 `internal_margin`**。
4. **本地回环与零浏览器存储**：
   - `copilot/server.py` 强制仅监听 IPv4 `127.0.0.1`，校验 `Host` 与 `Origin` 头并附带 `Cache-Control: no-store`；
   - 前端静态资源（`copilot/static/`）经自动化测试证实零 `localStorage` / `sessionStorage` / `indexedDB` / `document.cookie`，零外部 `http(s)://` CDN；
   - LLM 鉴权凭据仅在运行进程内存临时注入（如无回显子 Shell 读取环境变量），401/超时/格式异常均降级为 **Deterministic Replay Mode** 且不回显 URL、响应体或凭据。

---

## 3. 站外宏观抓取合规声明（零登录墙 · `robots.txt` · `timeout=5`）

1. **零登录墙与公开权威来源**：白名单仅收录中国政府网公开统计公报（`https://www.gov.cn/lianbo/202602/content_7059980.htm`，统计期截至 `2025-12-31`），仅提取 4 个适配品类的公开汇总零售额同比增速（服饰鞋包 +3.2%、家居日用 +6.3%、美妆母婴 +5.1%、运动玩具 +15.7%），**不与赛题批次日历强行配对，不推断任何单品销量**。
2. **先验 `robots.txt` 与失败关闭**：所有 HTTP 请求禁用代理与重定向，强制通过 `urllib.request.urlopen(req, timeout=5)` 先拉取并用标准库 `RobotFileParser.parse()` 校验 `robots.txt`（整体工作预算 `4.75s < 5s`，超时实测 `4.761s` 精确兜底）。
   - 中国政府网（`www.gov.cn/robots.txt`）：HTTP 200，`robots_ok=true`，准予采集并保存 `robots_sha256`、`content_sha256`、`excerpt_sha256` 及双时间戳；
   - 国家统计局（`www.stats.gov.cn/robots.txt`）：HTTP 404，预设失败关闭，仅留探测记录；
   - 商务部（`www.mofcom.gov.cn/robots.txt`）：HTTP 200 但拒绝通用爬虫，预设失败关闭，仅留探测记录；
   - 未覆盖品类（如「数码车品」「其他或未知」）：如实记录 `outside_coverage` 负向证据，回退纯站内方案 A。

---

## 4. 实采交互真实授权与口径声明

- **诚实说明口径**：在 `copilot/data/evidence_chain.jsonl` 记录的 **28 案 `live_human_api` 实时多轮交互**与 **10 案双向推翻闭环**中，**第 1 案（`CASE-007`）由参赛选手本人在 Web UI 完成，第 2–28 案经选手明确授权由浏览器代理在真实 Web UI 执行全盲态实时多轮交互并由选手复核**。本声明不虚构外部买手团队，所有会话时间、追问次数、实时百炼 token 与哈希链均原样留证可供第三方复验。
- **模式严格隔离**：`live_human_api`（28 案）、`mechanism_replay_40`（40/40 机制覆盖）与 `h2_auto_blind`（200 案 H2 盲测）分目录独立归档，校验器强制隔离计数，绝不混同。

关联文档：[一页产品说明](copilot_one_pager.md) · [实采与证据索引](evidence_index.md) · [过程与双定量证伪](process_and_falsified_hypotheses.md) · [《AI 协作记录》源稿](AI协作记录.md)
