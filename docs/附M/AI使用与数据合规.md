# AI 使用与数据合规（冻结终版 · `m2-light-pair-p85-v1`）

> 完整工具清单、零密钥/零外发 ID/零登录墙声明与实测 token/成本披露见主交付文档 [docs/ai_compliance_declaration.md](../ai_compliance_declaration.md)。

| 环节 | 终版输入与合规边界 |
| --- | --- |
| **概率与双视图归因** | 来自正式冻结主模型 **`light-pair-p85`（`m2-light-pair-p85-v1`）**。严格按官方不对称代价矩阵计算放行/驳回期望效用差 `ΔU`；同步提供字段遮蔽反事实归因与原生 LightGBM `pred_contrib` 分档贡献。 |
| **实时追问（`qwen-plus`）** | 自由文本在本机映射为受限意图主题；发往阿里云百炼 `chat_completions` 的请求**仅含固定提示与 4 个枚举分箱字段**（`main_cate / style_theme / season_scene / region`），绝不外发真实 ID、原表行、属性原文或追问原文本；数值与裁决全部由本地确定性规则计算。 |
| **站外合规宏观** | 仅直连中国政府网公开统计公报（`https://www.gov.cn/lianbo/202602/content_7059980.htm`，`event_time=2025-12-31`），强制禁代理、禁重定向、先查 `robots.txt` 且 `timeout=5s`（预算 `4.75s`），覆盖服饰鞋包(+3.2%)、家居日用(+6.3%)、美妆母婴(+5.1%)、运动玩具(+15.7%) 四类目；未覆盖品类如实记 `outside_coverage` 负向证据，国家统计局与商务部因 `robots.txt` 拒绝而失败关闭。 |
| **裁决与零存储** | 服务仅监听 IPv4 `127.0.0.1`，零 `localStorage/sessionStorage/indexedDB/cookie`，零外部 CDN；晚揭晓且原始行仅在显式查看时经回环在浏览器内存临时展示。 |

**实测用量与真实授权口径**：28 案 `live_human_api` 实采共触发 29 次百炼 `qwen-plus` 调用（全部 HTTP 200，合计 **`2,831 tokens`**），其中第 1 案（`CASE-007`）由参赛选手本人在 Web UI 完成，第 2–28 案经选手明确授权由浏览器代理在真实 Web UI 执行全盲态实时多轮交互并由选手复核。独立 H2 200 样本盲测共消耗 **`130,124`** 有效 tokens（200/200 HTTP 200）。所有源码、公开证据链与报告均通过 P0-4 零密钥、零原表、零个人隐私扫描。

[主合规声明](../ai_compliance_declaration.md) · [主证据索引](../evidence_index.md) · [附 M 交付索引](README.md)
