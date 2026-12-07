# SHEIN AI 创新挑战赛 · O1 爆品早知道（队伍：Monkey）

> **参赛队伍**：`Monkey`（1 人全栈：算法建模、附M 工程实现、数据分析与报告演示；官网 STEP 01 已完成报名）  
> **公网代码仓库**：[https://github.com/Monkey181x/shein-ai-challenge-o1](https://github.com/Monkey181x/shein-ai-challenge-o1)  
> **正式冻结主模型**：`light-pair-p85`（`MODEL_VERSION = "m2-light-pair-p85-v1"`，默认入口 `predict.py`）  
> **数据与合规底线**：零密钥入库、零官方原表入库、零真实个人隐私信息；主赛题离线无外网、单核确定性可复现。

---

## 1. 项目定位与核心结果速览

本项目面向跨境快时尚新品**上架首日（Day 0）潜爆识别与放行/驳回决策**（主赛题 O1），同时交付可直接对接买手复核场景的**人机协同选品审核 Copilot（附M 扩展模块）**。两者在代码与数据边界上严格隔离：主赛题模型完全离线且不接入任何 LLM 或站外信号；附M Copilot 仅以主模型冻结输出与站外合规宏观证据辅助买手处理高冲突临界样本。

### 1.1 主赛题冻结模型成绩（`light-pair-p85`，全量实测）

- **架构概要**：`F1–F5` 共 **77 列**稠密上架日特征驱动双基座概率模型（按店 5 折 LightGBM + XGBoost，按前序时间折对数损失定权融合），叠加 **59 列 Shop-Masked 轻量冷启动专家**（屏蔽全部 `F2` 店铺月表、店铺/供应商目标编码与冷店标记），按四象限固定权重（纯冷 **`0.85`** / 未见有历史 `0.30` / 已见无历史 `0.20` / 已见有历史 `0.15`）混合排序期望增益分；放行/驳回决策采用官方不对称代价矩阵下的**贝叶斯最小期望损失闭式边际 `U(x) >= 0`**。
- **官方四视图实测成绩**（详见 `docs/O1_方案报告.pdf` 与私有日志 `data/logs/M2_freeze_report.md`）：

| 视图 | 测试行 | 官方冷商品 | `macro_ndcg_adj` | `cold_ndcg_adj` | `decision_increment` | 官方总分 `total` | 放行率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `Val-Std`（B05 标准） | 4,321 | 1,020 | 0.46303530 | 0.50753476 | 0.22097378 | **0.37155063** | 57.9495% |
| `Val-Lag2`（B05 滞后月表） | 4,321 | 1,020 | 0.46871216 | 0.50753476 | 0.21924517 | **0.37358408** | 58.0884% |
| `Val-B03`（早窗滚动） | 3,584 | 1,096 | 0.34265408 | 0.57669740 | 0.04765784 | **0.25274078** | 51.7857% |
| `Val-B04`（早窗滚动） | 3,061 | 745 | 0.39341590 | 0.49706704 | 0.13529922 | **0.30260736** | 58.8697% |

- **主窗加权总分 `Score_CV`**：`0.3 * Val-Std + 0.7 * Val-Lag2` = **`0.37297404`**
  - 相对官方基线 `0.284`：**`+0.08897404`**（200 次按店 Bootstrap 95% CI：`[+0.02890588, +0.12002827]`）
  - 相对 M1 保底 `0.27007815`：**`+0.10289589`**（配对 95% CI：`[+0.05463895, +0.14191879]`）
  - 全部 **4/4** 视图冷启动 `NDCG@100_adj` 一致优于 M1 与无专家双基座 `lgb-xgb`（单窗/加权配对 CI 跨零已如实披露）
- **单核净室性能与确定性**（`workers=1`、`sandbox-exec` 断网只读隔离）：
  - `B06`（Public 3,000 行）墙钟耗时 **`112.20s` / `110.50s`**（按线上 x86 `1.8x–2.0x` 折算约 `202–224s`，远低于 `600s` 硬限）
  - 全 7 次净室回放峰值 RSS **`384.72 MiB`**（`403,406,848 B`，低于 `2 GB` 上限）
  - 跨 `PYTHONHASHSEED=101/997` 在 B05/B06 **逐字节 SHA-256 一致**；`B05-shuffle`、`B05-future (B99)`、`B07-synthetic` 扰动全通过
  - 公开榜预测 `submission_public.csv`（3,000 行、官方校验 0 错）：总放行率 **`59.1667%`**（全托管 `83.1098%` / 半托管 `1.9713%` / 自运营 `21.2121%`）

### 1.2 附M 选品审核 Copilot 核心实据

- **在线实采闭环（`copilot/data/evidence_chain.jsonl`）**：已通过 `copilot/cli.py --verify` 加密哈希链验签（`thresholds_met: true`）：
  - **`28 / 25`** 独立高冲突盲审 `live_human_api` 交互（真实百炼 `qwen-plus` 在线调用 29 次、合计 `2,831 tokens`）
  - **`10 / 7`** 追问推翻闭环（正向打捞 `驳回→放行` **5** 例 + 反向拦截 `放行→驳回` **5** 例：`CASE-004, CASE-007, CASE-010, CASE-017, CASE-020, CASE-024, CASE-027, CASE-031, CASE-036, CASE-038`）
  - **`155`** 条审计记录（`last_audit_sha256: 79e1e61ded7ee69ae89faca4df593b5fa8b177f68bcf0381324c8feee7b47cbe`）与 **`39`** 条大陆直连合规宏观快照（36 成功 + 3 越界负向证据）
  - **诚实说明口径**：第 1 案（`CASE-007`）由参赛选手本人在 Web UI 完成，第 2–28 案经选手明确授权由浏览器代理在真实 Web UI 执行全盲态实时多轮交互并由选手复核。
- **独立口径严格分列**：
  - `40/40` 分歧机制全覆盖验证位于 `data/logs/m3_mechanism_40/`（`mode="mechanism_replay_40"`，不计入 `live_human_api`）；
  - **H2 200 条真实百炼盲测**位于 `data/copilot/m3_h2/`（`mode="h2_auto_blind"`）：协议主检验 `δ=0.15` **诚实证伪**（`supports_h2=false`），无护栏 LLM 全量接管总损恶化至 `306`（vs 纯模型 `298`），而预登记灵敏度边界 `δ=0.65`（**82.5% 机审直通 + 17.5% 临界区 Copilot**）取得五组最低总损 **`276`**（严格前序 150 条 **`196`**，按店 95% CI 跨零不宣称显著）。

---

## 2. 5 分钟零密钥复现指南

### 2.1 运行环境

- **Python**：`3.9.6`（推荐虚拟环境 `.venv39`；附M Copilot 仅依赖 Python 3.9+ 标准库，零外部依赖、零前端构建）
- **主赛题 6 个白名单依赖**：`numpy==1.26.4`、`pandas==2.2.3`、`scipy==1.13.1`、`scikit-learn==1.5.2`、`lightgbm==4.5.0`、`xgboost==2.1.4`

```sh
# 可选：一键检查或初始化本地虚拟环境
scripts/setup_env.sh
.venv39/bin/python -B scripts/check_env.py
```

### 2.2 主赛题推理复现（完全离线、零密钥）

将官方数据目录（含 `train.csv`、`test.csv`、`shop.csv`、`shop_hist_monthly.csv`、`category_trend.csv`）传入 `--data-dir`：

```sh
# 单核确定性全流程训练与预测（本机 B06 实测约 110–112s，峰值 RSS ~385 MiB）
PYTHONHASHSEED=101 .venv39/bin/python -B predict.py \
  --data-dir /path/to/official_data_dir \
  --out /tmp/submission_public.csv

# 若已持有本地官方校验脚本，可执行格式与完整性验证
.venv39/bin/python -B /path/to/validate_submission.py \
  --pred /tmp/submission_public.csv \
  --items /path/to/official_data_dir/test.csv
```

### 2.3 附M Copilot 零密钥离线复现（< 1 分钟）

无需任何 API Key 或官方私有 CSV，直接基于仓库内公开脱敏回放包（`copilot/data/replay_bundle.json`）与固化证据链（`copilot/data/evidence_chain.jsonl`）即可完成全链路验真：

```sh
# 1) 验证公开脱敏证据链哈希与双进度达标（28/25 交互、10/7 双向推翻、thresholds_met: true）
python3 copilot/cli.py --verify

# 2) 运行本地双协议、401 脱敏、超时回退、防篡改与断点续审自检（约 28 秒，4/4 全绿）
python3 copilot/cli.py --self-check

# 3) 导出 28 案高冲突盲审优先队列（纯 JSON 输出至 stdout，双进度输出至 stderr）
python3 copilot/cli.py --replay --priority-only > /tmp/priority_28.json

# 4) 启动本地离线演示 Web UI（仅监听 127.0.0.1，浏览器打开 http://127.0.0.1:8765/）
python3 copilot/server.py --port 8765 --offline
```

---

## 3. 仓库目录结构与交付索引

```text
.
├── README.md                                 # 本文件：项目总览与 5 分钟零密钥复现指南
├── predict.py                                # 主赛题冻结推理入口（m2-light-pair-p85-v1）
├── src/o1/                                   # 主赛题 16 个模块化源码文件（单文件 ≤ 233 行）
├── copilot/                                  # 附M 选品审核 Copilot（纯标准库，零前端构建）
│   ├── README.md                             # Copilot 离线/在线启动与 CLI 详细说明
│   ├── server.py / cli.py                    # Web 服务（127.0.0.1）与评估/验签 CLI 入口
│   ├── data/
│   │   ├── replay_bundle.json                # 公开脱敏 40 案冻结 p85 盲审回放包
│   │   ├── replay_bundle_native.json         # 原生 pred_contrib 分档 logit 归因侧车
│   │   ├── m2_feature_labels_v1.json         # 归因中文白名单
│   │   ├── evidence_chain.jsonl              # 固化脱敏实采证据链（155 审计 + 39 宏观）
│   │   └── config.example.json               # 空占位配置模板（零密钥）
│   └── static/                               # 零构建、零 CDN、零本地存储的前端界面
├── docs/                                     # 方案报告、AI 协作记录与附M 五件套
│   ├── O1_方案报告.md / O1_方案报告.pdf       # M4 正式方案报告（≤ 10 页，含 P1–P2 作品说明单）
│   ├── AI协作记录.md / AI协作记录.pdf         # M4 官方《AI 协作记录》
│   ├── copilot_one_pager.md                  # 附M 一页产品说明
│   ├── evidence_index.md                     # 28 案在线交互 + 10 案双向推翻逐案检索索引
│   ├── ai_compliance_declaration.md          # AI 使用与数据合规声明
│   ├── process_and_falsified_hypotheses.md   # 过程记录与 H1/H2/负向消融定量证伪
│   └── 附M/                                  # 附M 兼容索引与 H2 冻结前评估协议（哈希锁定）
├── scripts/                                  # 评测、净室门禁、打包、H1/H2 及报告渲染脚本
└── video/                                    # M4 演示视频与可复现构建脚本
    ├── O1_demo_video.mp4                     # 终版演示视频（1080p 30fps，4:36，16.74 MB）
    ├── storyboard.md                         # 14 镜分镜脚本与旁白逐字稿
    ├── build_video.sh                        # 一键视频复现构建脚本
    └── build_audio.py / build_slides.py / compose_video.py  # 旁白合成、分镜与合成模块
```

### 文档快速跳转

- 附M 一页产品说明：[docs/copilot_one_pager.md](docs/copilot_one_pager.md)
- 附M 实采与 H2/机制覆盖证据索引：[docs/evidence_index.md](docs/evidence_index.md)
- AI 使用与数据合规声明：[docs/ai_compliance_declaration.md](docs/ai_compliance_declaration.md)
- 过程记录与双定量证伪（H1 / 负向消融 / p50 vs p85 / H2）：[docs/process_and_falsified_hypotheses.md](docs/process_and_falsified_hypotheses.md)
- Copilot 启动与命令行说明：[copilot/README.md](copilot/README.md)
- 方案报告 Markdown 源稿：[docs/O1_方案报告.md](docs/O1_方案报告.md)（PDF 位于 `docs/O1_方案报告.pdf`）
- AI 协作记录 Markdown 源稿：[docs/AI协作记录.md](docs/AI协作记录.md)（PDF 位于 `docs/AI协作记录.pdf`）
- 演示视频分镜与成片：[video/storyboard.md](video/storyboard.md)（终版视频位于 `video/O1_demo_video.mp4`）

---

## 4. 合规与防泄漏声明

1. **零官方原表与零预测文件入库**：`.gitignore` 强制屏蔽 `/data/`、`/dist/`、`*.csv`、`*.zip`、模型二进制与 `.env*`；仓库内仅包含脱敏分箱回放包与经 P0-4 扫描通过的加密哈希证据链。
2. **零密钥与零个人隐私**：任何源码、配置模板、证据链与 PDF 报告均不含 API Key、真实姓名、手机号、学号或邮箱账号；浏览器端零 `localStorage` / `sessionStorage` / `indexedDB` / `cookie`。
3. **合规外网与零登录墙**：宏观数据仅直连中国政府网公开统计公报（先验证 `robots.txt` 且 `timeout=5s` 强制超时关闭），不携带任何赛题 ID 或原始属性文本；详细边界见 [docs/ai_compliance_declaration.md](docs/ai_compliance_declaration.md)。
