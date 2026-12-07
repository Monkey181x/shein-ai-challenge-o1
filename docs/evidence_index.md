# 附M 实采交互、机制覆盖与 H2 盲测证据索引

本文汇总附M Copilot 的全部可复验哈希链与实验实据，并将**三类运行模式严格分列口径**，绝不混同统计：
1. **`live_human_api`（真实在线 Web UI 多轮交互）**：固化于仓库公开文件 `copilot/data/evidence_chain.jsonl`（源自本机原件 `data/copilot/m3_live_buyer/`），共 **28** 条独立高冲突盲审案、**10** 条双向推翻闭环。
2. **`mechanism_replay_40`（40/40 分歧案机制全覆盖）**：独立归档于 `data/logs/m3_mechanism_40/`，`live_human_api` 计数恒为 `0`。
3. **`h2_auto_blind`（200 条独立样本百炼盲测）**：独立归档于 `data/copilot/m3_h2/`，`live_human_api` 计数恒为 `0`。

---

## 1. 核心产物 SHA-256 与一键验签

| 证据产物 | 路径 | 规模 | SHA-256 | 校验状态 |
|---|---|---|---|---|
| **公开固化实采证据链** | `copilot/data/evidence_chain.jsonl` | 194 行（39 宏观 + 155 审计，157,233 B） | `df3ed10803858d4d99a8029d0ee2671963ca9335fa1ebadc4a2c9361ffbac34a` | P0-4 零泄漏；`--verify` 退出 0，`thresholds_met: true` |
| 公开脱敏回放包（40 案） | `copilot/data/replay_bundle.json` | 40 案（`v1/final`，冻结 `p85`） | `1f075958363048de426c100ad1fb02806233aa802554b7fbc60c541aac9b2792` | 与私有 `data/copilot/replay_bundle_v1.json` 逐字节一致 |
| 原生归因侧车 | `copilot/data/replay_bundle_native.json` | 40 案分档 logit 贡献 | `803eb274f4c9f0b6c3ba51ba67757f7c5863b956c41eac20615ba22ee018a480` | 散列绑定回放包 |
| 归因中文白名单 | `copilot/data/m2_feature_labels_v1.json` | 23/23 已用归因 100% 命中 | `293fea471f38cf78f0c6fadfb159755caa6bb166fd8c55df15d15a63acd5c5d6` | 原件未改 |
| 末条审计记录哈希 | `copilot/data/evidence_chain.jsonl` (`audit #155`) | 155 条链式 SHA-256 | `79e1e61ded7ee69ae89faca4df593b5fa8b177f68bcf0381324c8feee7b47cbe` | 与 `data/copilot/m3_live_buyer/audit.jsonl` 逐字节一致 |
| 末条宏观记录哈希 | `copilot/data/evidence_chain.jsonl` (`evidence #39`) | 39 条（36 成功 + 3 越界） | `80b87e755303d3e473cd01171f1ceaa539a1ffcebce5ab421af4f20de6066ca4` | 与 `data/copilot/m3_live_buyer/evidence.jsonl` 逐字节一致 |

**一键重验命令**（仓库根目录执行，零密钥、零私有数据要求）：

```sh
python3 copilot/cli.py --verify
python3 copilot/cli.py --verify --log-dir copilot/data/evidence_chain.jsonl
python3 copilot/cli.py --status --log-dir copilot/data/evidence_chain.jsonl
```

---

## 2. 28 案 `live_human_api` 在线交互与 10 案双向推翻逐案索引

- **时间跨度**：`2026-12-07T08:22:37.506+00:00` 至 `2026-12-07T08:42:31.104+00:00`（UTC）
- **在线大模型调用**：阿里云百炼 `qwen-plus`（`chat_completions`），共 **29** 次实时追问全部 HTTP 200（`llm_status="ok"`），合计消耗 **`2,831 tokens`**（约 `97.6 tokens/次`）。
- **宏观证据来源**：中国政府网《中华人民共和国2025年国民经济和社会发展统计公报》（`https://www.gov.cn/lianbo/202602/content_7059980.htm`，统计期 `event_time=2025-12-31`，全文 `content_sha256=38d8d7d241b8854aa35495855bbf8f9a7dcf7cb4bf3416515590a0ef615383cd`，`https://www.gov.cn/robots.txt` 返回 HTTP 200 且 `robots_ok=true`）。其中「数码车品」2 案（3 次查询）如实触发白名单未覆盖负向证据 `outside_coverage`。
- **执行方式诚实声明**：**第 1 案（`CASE-007`）由参赛选手本人在 Web UI 完成**，**第 2–28 案经选手明确授权由浏览器代理在真实 Web UI 执行全盲态实时多轮交互并由选手复核**。
- **10 条双向推翻闭环总览（`10 / 7` 达标）**：
  - **正向打捞（`驳回→放行`，5 例）**：`CASE-007`（运动玩具·全托管，由模型初判驳回经反事实+宏观翻转为放行）、`CASE-031`（服饰鞋包·自运营）、`CASE-036`（运动玩具·全托管）、`CASE-038`（服饰鞋包·半托管）、`CASE-020`（服饰鞋包·半托管）
  - **反向拦截（`放行→驳回`，5 例）**：`CASE-010`（服饰鞋包·自运营，R01）、`CASE-017`（服饰鞋包·自运营，R01）、`CASE-024`（服饰鞋包·自运营，R01）、`CASE-027`（家居日用·全托管，R03）、`CASE-004`（服饰鞋包·全托管，R09）

| # | 案例号 | 品类 | 模式 | 原始 `ΔU` | 机审初荐 / 初判 | 终判（理由码） | 推翻方向 | 末次宏观摘录（方向/状态） | 宏观抓取 UTC 时间 | 宏观 `sha256` 前12位 | 追问主题（实时 token） | 终判审计 `sha256` 前16位 | 执行口径 |
|---:|---|---|---|---:|---|---|---|---|---|---|---|---|---|
| 01 | `CASE-007` | 运动玩具 | 全托管 | `-0.391` | 驳回 / 放行 | 放行（R02） | **驳回→放行** | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:22:38.048+00:00` | `74b47a83de58` | `return_risk+shop_counterfactual`（194 tok） | `2d2b5f3feb628f90` | 选手本人 |
| 02 | `CASE-010` | 服饰鞋包 | 自运营 | `+2.059` | 放行 / 放行 | 驳回（R01） | **放行→驳回** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:40:07.365+00:00` | `dd644dcddf47` | `return_risk`（98 tok） | `abcb9bee9157dd23` | 授权代理+选手复核 |
| 03 | `CASE-013` | 家居日用 | 全托管 | `+0.124` | 放行 / 放行 | 放行（R12） | 维持 | 日用品类增长6.3%（`positive`） | `2026-12-07T08:40:11.533+00:00` | `79c72d886a69` | `shop_counterfactual`（98 tok） | `7aa6dc320625922e` | 授权代理+选手复核 |
| 04 | `CASE-017` | 服饰鞋包 | 自运营 | `+2.025` | 放行 / 放行 | 驳回（R01） | **放行→驳回** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:40:15.543+00:00` | `67a6290a4592` | `return_risk`（98 tok） | `92e75358318cdaa2` | 授权代理+选手复核 |
| 05 | `CASE-040` | 服饰鞋包 | 自运营 | `-1.405` | 驳回 / 驳回 | 驳回（R06） | 维持 | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:40:18.880+00:00` | `07dbdf15bf49` | `shop_counterfactual`（98 tok） | `d68e78f81d7348bc` | 授权代理+选手复核 |
| 06 | `CASE-024` | 服饰鞋包 | 自运营 | `+2.116` | 放行 / 放行 | 驳回（R01） | **放行→驳回** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:40:21.066+00:00` | `f4ae5360d4e4` | `return_risk`（98 tok） | `612f58fb120f2eeb` | 授权代理+选手复核 |
| 07 | `CASE-021` | 运动玩具 | 全托管 | `+0.184` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:40:24.027+00:00` | `4f6050ee237a` | `shop_counterfactual`（97 tok） | `7a0be1bcc8436147` | 授权代理+选手复核 |
| 08 | `CASE-027` | 家居日用 | 全托管 | `+0.796` | 放行 / 放行 | 驳回（R03） | **放行→驳回** | 日用品类增长6.3%（`positive`） | `2026-12-07T08:41:11.851+00:00` | `aefd0eab3f8a` | `return_risk`（98 tok） | `7623f8e8a1919d73` | 授权代理+选手复核 |
| 09 | `CASE-031` | 服饰鞋包 | 自运营 | `-1.559` | 驳回 / 驳回 | 放行（R06） | **驳回→放行** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:41:15.892+00:00` | `46b37eddad7d` | `shop_counterfactual`（98 tok） | `24be8522ef02f598` | 授权代理+选手复核 |
| 10 | `CASE-030` | 运动玩具 | 全托管 | `+2.057` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:41:19.664+00:00` | `e55799ee8123` | `return_risk`（97 tok） | `56c777cc357d9676` | 授权代理+选手复核 |
| 11 | `CASE-023` | 家居日用 | 全托管 | `+0.183` | 放行 / 放行 | 放行（R06） | 维持 | 日用品类增长6.3%（`positive`） | `2026-12-07T08:41:22.802+00:00` | `b9b1b0d402ef` | `shop_counterfactual`（98 tok） | `ea8584c80f108472` | 授权代理+选手复核 |
| 12 | `CASE-037` | 数码车品 | 全托管 | `+1.589` | 放行 / 放行 | 放行（R12） | 维持 | 白名单未覆盖（`outside_coverage`） | `2026-12-07T08:41:25.134+00:00` | `fb9e740bcc64` | `return_risk`（98 tok） | `535f0d6fe0aa7217` | 授权代理+选手复核 |
| 13 | `CASE-036` | 运动玩具 | 全托管 | `-0.656` | 驳回 / 驳回 | 放行（R06） | **驳回→放行** | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:41:27.994+00:00` | `ba2335410a2f` | `shop_counterfactual`（97 tok） | `e9c744b8c2f69b04` | 授权代理+选手复核 |
| 14 | `CASE-019` | 运动玩具 | 全托管 | `+1.126` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:41:30.601+00:00` | `0f3921abe0a5` | `return_risk`（97 tok） | `16620e896b8902b4` | 授权代理+选手复核 |
| 15 | `CASE-012` | 运动玩具 | 全托管 | `+0.555` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:41:33.177+00:00` | `6a6eb14fb47a` | `shop_counterfactual`（97 tok） | `cc31281e256adfdc` | 授权代理+选手复核 |
| 16 | `CASE-004` | 服饰鞋包 | 全托管 | `+1.926` | 放行 / 放行 | 驳回（R09） | **放行→驳回** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:41:35.904+00:00` | `4e2164572cca` | `return_risk`（98 tok） | `dc45d9b67b4a7be8` | 授权代理+选手复核 |
| 17 | `CASE-038` | 服饰鞋包 | 半托管 | `-1.858` | 驳回 / 驳回 | 放行（R06） | **驳回→放行** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:41:38.682+00:00` | `cf4f897ac9b0` | `shop_counterfactual`（98 tok） | `5b79c217299f0097` | 授权代理+选手复核 |
| 18 | `CASE-028` | 数码车品 | 全托管 | `+2.463` | 放行 / 放行 | 放行（R12） | 维持 | 白名单未覆盖（`outside_coverage`） | `2026-12-07T08:41:57.937+00:00` | `c405ba9469d6` | `return_risk`（98 tok） | `2bb87a5132944be6` | 授权代理+选手复核 |
| 19 | `CASE-016` | 运动玩具 | 全托管 | `+0.404` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:42:02.994+00:00` | `6a0e7960e738` | `shop_counterfactual`（97 tok） | `8ffeda49a18fb20d` | 授权代理+选手复核 |
| 20 | `CASE-018` | 运动玩具 | 全托管 | `+0.823` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:42:06.789+00:00` | `0c3da4d1d170` | `return_risk`（97 tok） | `de308f1848955452` | 授权代理+选手复核 |
| 21 | `CASE-020` | 服饰鞋包 | 半托管 | `-2.302` | 驳回 / 驳回 | 放行（R06） | **驳回→放行** | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:42:10.433+00:00` | `daf031d2bd86` | `shop_counterfactual`（98 tok） | `b2dda3d858ec8246` | 授权代理+选手复核 |
| 22 | `CASE-032` | 服饰鞋包 | 全托管 | `+1.374` | 放行 / 放行 | 放行（R12） | 维持 | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:42:13.082+00:00` | `70366a79f1f5` | `return_risk`（98 tok） | `fbd2c16baf14caa1` | 授权代理+选手复核 |
| 23 | `CASE-005` | 运动玩具 | 全托管 | `+0.527` | 放行 / 放行 | 放行（R12） | 维持 | 体育、娱乐用品类增长15.7%（`positive`） | `2026-12-07T08:42:15.798+00:00` | `7c20c20c4635` | `shop_counterfactual`（97 tok） | `9e256fe9e10c06f7` | 授权代理+选手复核 |
| 24 | `CASE-033` | 服饰鞋包 | 全托管 | `+1.884` | 放行 / 放行 | 放行（R12） | 维持 | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:42:18.542+00:00` | `7e7c7932037a` | `return_risk`（98 tok） | `d67858f0a256f4c2` | 授权代理+选手复核 |
| 25 | `CASE-039` | 服饰鞋包 | 半托管 | `-2.584` | 驳回 / 驳回 | 驳回（R06） | 维持 | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:42:21.427+00:00` | `07c26d3725b8` | `shop_counterfactual`（98 tok） | `51e6f2811527e123` | 授权代理+选手复核 |
| 26 | `CASE-022` | 家居日用 | 全托管 | `+1.358` | 放行 / 放行 | 放行（R06） | 维持 | 日用品类增长6.3%（`positive`） | `2026-12-07T08:42:23.821+00:00` | `2badcc598035` | `supply_tension`（98 tok） | `49516eeb46058038` | 授权代理+选手复核 |
| 27 | `CASE-002` | 服饰鞋包 | 全托管 | `+1.094` | 放行 / 放行 | 放行（R12） | 维持 | 服装、鞋帽、针纺织品类增长3.2%（`positive`） | `2026-12-07T08:42:26.414+00:00` | `6e59789522f5` | `supply_tension`（98 tok） | `b02da48a00dcf259` | 授权代理+选手复核 |
| 28 | `CASE-025` | 美妆母婴 | 全托管 | `+3.292` | 放行 / 放行 | 放行（R06） | 维持 | 化妆品类增长5.1%（`positive`） | `2026-12-07T08:42:28.910+00:00` | `80b87e755303` | `supply_tension`（97 tok） | `79e1e61ded7ee69a` | 授权代理+选手复核 |

---

## 3. 独立归档验证（严格分列，不与 `live_human_api` 混计）

### 3.1 `40/40` 分歧案机制全覆盖（`mode="mechanism_replay_40"`）

- **私有位置**：`data/logs/m3_mechanism_40/{audit.jsonl,evidence.jsonl,verify.json}`
- **核心结果**：完整跑通 `CASE-001` 至 `CASE-040` 全部 **40/40（100%）** 分歧样本（`200` 条审计 + `40` 条离线宏观回退记录，`last_audit_sha256: 28a8574ef0330a2111f3f4f2c5cabafab0b56f4ced4a88a925b10970ad8ec9f1`）；验证器确认 `live_human_api = 0 / 25`、`question_reversal_closures = 0 / 7`，证明 40 案盲审结构、晚揭晓、防泄漏与断网降级链路无一异常。

### 3.2 `200` 样本 H2 真实百炼盲测（`mode="h2_auto_blind"`）

- **私有位置**：`data/copilot/m3_h2/` 及完整报告 `data/logs/M3_h2_report.md`
- **时序封存锚点**：
  - `blind.json`（SHA-256 `11c0fda55c9cd5fb...`）于 `2026-12-07T08:05:10.940+00:00` 先行写入独占封存 `seal.json`（SHA-256 `98b394f712521e1b...`）；
  - 随后完成 200/200 条真实 `qwen-plus` 盲测（`completed_at: 2026-12-07T08:10:15.573+00:00`，有效 `130,124 tokens`，`llm_blind_results.json` SHA-256 `6d93e9e443f97c89...`）；
  - 最后才在本地内存关联真值输出聚合结果（`evaluated_at: 2026-12-07T08:10:37.711+00:00`，`h2_evaluation_summary.json` SHA-256 `a921b2d816fbc63b...`，官方 `h2-evaluate` 判定 **`supports_h2: false`**）。
- **结论摘要**：详见 [docs/process_and_falsified_hypotheses.md](process_and_falsified_hypotheses.md)。

### 3.3 辅助工程门禁与负向宏观探针

- **断网零密钥全闭环**：`data/logs/m3_sandbox_offline/summary.json`（macOS `sandbox-exec` 断网实测，Server + CLI 双闭环耗时 **`0.568s`**）。
- **宏观源合规探针**：除中国政府网（`www.gov.cn`，`robots_ok=true`）外，候选源国家统计局（`www.stats.gov.cn/robots.txt` 返回 HTTP 404）与商务部（`www.mofcom.gov.cn/robots.txt` 拒绝通用爬虫）均严格遵守 `robots.txt` 预设失败关闭，仅保留负向探测记录（`data/logs/M3_preflight_macro/`）。

关联文档：[一页产品说明](copilot_one_pager.md) · [AI 使用与数据合规声明](ai_compliance_declaration.md) · [过程与双定量证伪](process_and_falsified_hypotheses.md) · [Copilot 启动说明](../copilot/README.md)
