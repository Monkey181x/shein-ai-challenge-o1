# 附 M 交付索引（冻结终版 · `m2-light-pair-p85-v1`）

> 主交付入口已收敛至仓库根目录与 `docs/` 标准路径；本目录同步保留中文兼容索引，并原样锁定 `H2冻结前评估协议.md`（SHA-256 绑定于 `data/copilot/m2_freeze.json`，严禁修改）。

| 交付物 | 标准路径（主交付） | 兼容入口（本目录） |
| --- | --- | --- |
| 项目总览与 5 分钟复现 | [根 README](../../README.md) | — |
| 可跑演示和 CLI | [Copilot 启动说明](../../copilot/README.md) | — |
| 一页产品说明 | [docs/copilot_one_pager.md](../copilot_one_pager.md) | [产品一页](产品一页.md) |
| 实采与机制/H2 证据索引 | [docs/evidence_index.md](../evidence_index.md) | [证据索引](证据索引.md) |
| AI 使用与数据合规声明 | [docs/ai_compliance_declaration.md](../ai_compliance_declaration.md) | [AI 使用与数据合规](AI使用与数据合规.md) |
| 过程记录与双定量证伪 | [docs/process_and_falsified_hypotheses.md](../process_and_falsified_hypotheses.md) | [过程与取舍](过程与取舍.md) |
| 终版实施与实采复核口径 | [docs/evidence_index.md](../evidence_index.md) | [终版实施流程](终版实施流程.md) |
| 独立 200 样本评估协议（哈希锁定） | — | [H2 冻结前评估协议](H2冻结前评估协议.md) |

**终版实测状态**：主模型已正式冻结为 `light-pair-p85`（`m2-light-pair-p85-v1`，历史候补 F3 已废弃）；`copilot/data/evidence_chain.jsonl` 已固化 **28/25** 条在线 `live_human_api` 交互与 **10/7** 条双向推翻闭环（5 正向 + 5 反向），`copilot/cli.py --verify` 退出 0 且 `thresholds_met: true`；`40/40` 机制覆盖与 `200` 样本 H2 盲测均已独立完成并归档。
