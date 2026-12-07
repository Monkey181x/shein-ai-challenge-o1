#!/usr/bin/env python3
"""Render 14 high-resolution 1920x1080 HTML/SVG slides via headless Chrome for O1 demo video.

- Reuses verified vector charts from data/logs/m4_assets/fig1..fig4.svg and real UI screenshot
  data/logs/m3_ui_preview/dual_counter_ui.png.
- Guarantees strict bottom safe zone (y = 944..1080) exclusively reserved for synced subtitles.
- Zero API keys, zero raw CSV rows, zero real IDs, zero personal PII.
"""

from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT / "data" / "logs" / "m4_assets"
UI_PNG = ROOT / "data" / "logs" / "m3_ui_preview" / "dual_counter_ui.png"
BUILD_DIR = ROOT / "data" / "logs" / "m4_video_build"
HTML_DIR = BUILD_DIR / "slides_html"
PNG_DIR = BUILD_DIR / "slides_png"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

ACTS = [
    (1, "01 痛点与账本"),
    (2, "02 模型与净室"),
    (3, "03 附M Copilot"),
    (4, "04 消融与ROI"),
    (5, "05 复现与合规"),
]


def inline_svg(svg_path: Path) -> str:
    txt = svg_path.read_text(encoding="utf-8")
    # Remove fixed width/height attributes on root <svg> so it scales crisply inside flex container
    import re
    txt = re.sub(r'\s+width="[^"]*"', '', txt, count=1)
    txt = re.sub(r'\s+height="[^"]*"', '', txt, count=1)
    txt = txt.replace('<svg ', '<svg style="width:100%;height:100%;max-width:100%;max-height:100%;display:block;" ', 1)
    return txt


def data_uri_png(png_path: Path) -> str:
    raw = png_path.read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


COMMON_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  width: 1920px;
  height: 1080px;
  overflow: hidden;
  font-family: 'PingFang SC', 'Hiragino Sans GB', -apple-system, BlinkMacSystemFont, sans-serif;
  background: #F4F7FA;
  color: #102A43;
  -webkit-font-smoothing: antialiased;
}
.canvas {
  width: 1920px;
  height: 1080px;
  position: relative;
  display: flex;
  flex-direction: column;
}
.canvas.dark {
  background: radial-gradient(circle at 82% 18%, rgba(20, 184, 166, 0.22), transparent 44%),
              linear-gradient(135deg, #091929 0%, #102A43 52%, #133C55 100%);
  color: #F8FAFC;
}
.topbar {
  height: 74px;
  padding: 0 48px;
  background: #0F2740;
  color: #F8FAFC;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 2px solid #0E7C7B;
  flex-shrink: 0;
}
.canvas.dark .topbar {
  background: rgba(8, 22, 37, 0.65);
  border-bottom: 1px solid rgba(20, 184, 166, 0.35);
}
.brand-row {
  display: flex;
  align-items: center;
  gap: 16px;
}
.logo-pill {
  background: linear-gradient(135deg, #0E7C7B, #14B8A6);
  color: #FFFFFF;
  font-weight: 800;
  font-size: 20px;
  padding: 6px 14px;
  border-radius: 10px;
  letter-spacing: 0.5px;
}
.brand-title {
  font-size: 21px;
  font-weight: 700;
  letter-spacing: 0.4px;
}
.brand-sub {
  font-size: 15px;
  color: #9FB3C8;
  margin-left: 8px;
  font-weight: 500;
}
.act-pills {
  display: flex;
  align-items: center;
  gap: 10px;
}
.act-pill {
  padding: 6px 14px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 600;
  color: #9FB3C8;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.10);
}
.act-pill.done {
  color: #99F6E4;
  background: rgba(14, 124, 123, 0.24);
  border-color: rgba(20, 184, 166, 0.40);
}
.act-pill.active {
  color: #FFFFFF;
  background: #0E7C7B;
  border-color: #2DD4BF;
  box-shadow: 0 0 14px rgba(20, 184, 166, 0.38);
}
.stage {
  height: 866px;
  padding: 26px 52px 16px 52px;
  display: flex;
  flex-direction: column;
  gap: 18px;
  overflow: hidden;
}
.subtitle-safe-zone {
  height: 140px;
  flex-shrink: 0;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  padding: 0 52px 14px 52px;
}
.scene-foot {
  font-size: 13px;
  color: #829AB1;
  letter-spacing: 0.4px;
}
.canvas.dark .scene-foot {
  color: rgba(159, 179, 200, 0.65);
}
.slide-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 24px;
}
.slide-h1 {
  font-size: 36px;
  font-weight: 800;
  color: #102A43;
  letter-spacing: -0.3px;
}
.slide-tag {
  font-size: 16px;
  font-weight: 700;
  color: #0E7C7B;
  background: #E6FFFA;
  border: 1px solid #99F6E4;
  padding: 6px 16px;
  border-radius: 999px;
  white-space: nowrap;
}
.card {
  background: #FFFFFF;
  border: 1px solid #D9E2EC;
  border-radius: 16px;
  padding: 22px 26px;
  box-shadow: 0 6px 20px rgba(16, 42, 67, 0.05);
}
.card-title {
  font-size: 20px;
  font-weight: 700;
  color: #102A43;
  margin-bottom: 14px;
  display: flex;
  align-items: center;
  gap: 10px;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #0E7C7B;
  display: inline-block;
}
.dot.amber { background: #D97706; }
.dot.red { background: #DC2626; }
.dot.blue { background: #2563EB; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 22px; flex: 1; min-height: 0; }
.grid-3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; }
.grid-4 { display: grid; grid-template-columns: repeat(4, 1fr); gap: 18px; }
.kpi-val { font-size: 40px; font-weight: 800; line-height: 1.1; }
.kpi-val.teal { color: #0E7C7B; }
.kpi-val.navy { color: #102A43; }
.kpi-val.amber { color: #D97706; }
.kpi-val.red { color: #C53030; }
.kpi-lbl { font-size: 15px; color: #486581; margin-top: 6px; font-weight: 600; }
.kpi-sub { font-size: 13.5px; color: #627D98; margin-top: 4px; }
table.clean {
  width: 100%;
  border-collapse: collapse;
  font-size: 16px;
}
table.clean th {
  background: #102A43;
  color: #FFFFFF;
  text-align: left;
  padding: 11px 14px;
  font-weight: 700;
  font-size: 15px;
}
table.clean th.num, table.clean td.num { text-align: right; font-variant-numeric: tabular-nums; }
table.clean td {
  padding: 11px 14px;
  border-bottom: 1px solid #E4EBF2;
  color: #243B53;
}
table.clean tr:nth-child(even) td { background: #F8FAFC; }
table.clean tr.hl td { background: #E6FFFA; font-weight: 700; color: #0B4F4E; }
.mono {
  font-family: 'SF Mono', 'Menlo', 'Monaco', monospace;
}
.terminal {
  background: #0B1929;
  color: #E2E8F0;
  border-radius: 16px;
  border: 1px solid #243B53;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  box-shadow: 0 10px 28px rgba(9, 25, 41, 0.22);
}
.term-bar {
  background: #14283D;
  padding: 10px 18px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  color: #9FB3C8;
  border-bottom: 1px solid #243B53;
}
.term-dot { width: 11px; height: 11px; border-radius: 50%; display: inline-block; }
.term-body {
  padding: 18px 22px;
  font-family: 'SF Mono', 'Menlo', monospace;
  font-size: 15px;
  line-height: 1.62;
  white-space: pre-wrap;
  overflow: hidden;
}
.t-dim { color: #829AB1; }
.t-green { color: #34D399; font-weight: 700; }
.t-teal { color: #2DD4BF; font-weight: 700; }
.t-amber { color: #FBBF24; font-weight: 700; }
.t-red { color: #F87171; font-weight: 700; }
.t-white { color: #FFFFFF; font-weight: 700; }
.badge {
  display: inline-block;
  padding: 4px 12px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 700;
}
.badge.green { background: #D1FAE5; color: #065F46; }
.badge.red { background: #FEE2E2; color: #991B1B; }
.badge.amber { background: #FEF3C7; color: #92400E; }
.badge.navy { background: #E2E8F0; color: #102A43; }
.chart-frame {
  background: #FFFFFF;
  border: 1px solid #D9E2EC;
  border-radius: 16px;
  padding: 14px 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 6px 20px rgba(16, 42, 67, 0.05);
  overflow: hidden;
}
.chart-frame img, .chart-frame svg {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
.strip-3 {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.strip-box {
  background: #FFFFFF;
  border: 1px solid #D9E2EC;
  border-left: 5px solid #0E7C7B;
  border-radius: 12px;
  padding: 14px 18px;
}
.strip-box.amber { border-left-color: #D97706; }
.strip-box.red { border-left-color: #DC2626; }
.strip-box.navy { border-left-color: #102A43; }
.strip-title { font-size: 16.5px; font-weight: 800; color: #102A43; margin-bottom: 4px; }
.strip-desc { font-size: 14.5px; color: #486581; line-height: 1.45; }
"""


def render_shell(scene_id: str, act: int, dark: bool, body_html: str, foot_right: str) -> str:
    pills = []
    for a_num, a_label in ACTS:
        cls = "active" if a_num == act else ("done" if a_num < act else "")
        pills.append(f'<span class="act-pill {cls}">{a_label}</span>')
    cls_canvas = "canvas dark" if dark else "canvas"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<style>{COMMON_CSS}</style>
</head>
<body>
<div class="{cls_canvas}">
  <header class="topbar">
    <div class="brand-row">
      <span class="logo-pill">O1</span>
      <span class="brand-title">SHEIN AI 创新挑战赛 · 爆品早知道</span>
      <span class="brand-sub">队伍：Monkey（1 人全栈）</span>
    </div>
    <div class="act-pills">{''.join(pills)}</div>
  </header>
  <main class="stage">
    {body_html}
  </main>
  <footer class="subtitle-safe-zone">
    <span class="scene-foot">{scene_id} · m2-light-pair-p85-v1</span>
    <span class="scene-foot">{foot_right}</span>
  </footer>
</div>
</body>
</html>"""


def build_all_slides() -> List[Path]:
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    PNG_DIR.mkdir(parents=True, exist_ok=True)

    fig1 = inline_svg(ASSETS_DIR / "fig1_architecture.svg")
    fig2 = inline_svg(ASSETS_DIR / "fig2_ablation_and_sensitivity.svg")
    fig3 = inline_svg(ASSETS_DIR / "fig3_h1_and_h2_falsification.svg")
    fig4 = inline_svg(ASSETS_DIR / "fig4_cleanroom_and_roi.svg")
    ui_shot = data_uri_png(UI_PNG)

    slides_html: Dict[str, str] = {}

    # S01: Dark Hero Cover
    slides_html["S01"] = render_shell(
        "S01",
        1,
        True,
        """
        <div style="flex:1; display:flex; flex-direction:column; justify-content:center; gap:34px; padding:12px 16px;">
          <div>
            <div style="display:inline-flex; align-items:center; gap:12px; background:rgba(20,184,166,0.18); border:1px solid rgba(45,212,191,0.45); color:#99F6E4; padding:8px 20px; border-radius:999px; font-size:18px; font-weight:700; margin-bottom:24px;">
              SHEIN AI 创新挑战赛 · O1 爆品早知道（含附M 选品审核 Copilot）
            </div>
            <h1 style="font-size:66px; font-weight:800; line-height:1.18; letter-spacing:-0.8px; color:#FFFFFF; margin-bottom:18px;">
              新品首日潜爆识别与<br><span style="color:#2DD4BF;">贝叶斯护栏人机协同</span>工业方案
            </h1>
            <p style="font-size:24px; color:#CBD5E1; line-height:1.5; max-width:1380px;">
              冻结离线主模型 <strong style="color:#FFFFFF;">light-pair-p85</strong> × 物理隔离临界区 <strong style="color:#FFFFFF;">Copilot</strong>：兼顾单核离线门禁、冷启动排序与可审计双向推翻闭环
            </p>
          </div>

          <div class="grid-4" style="margin-top:8px;">
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(45,212,191,0.35); border-radius:18px; padding:24px;">
              <div style="font-size:15px; color:#99F6E4; font-weight:700;">官方双主窗 Score_CV</div>
              <div style="font-size:44px; font-weight:800; color:#FFFFFF; margin:8px 0 4px;">0.3730</div>
              <div style="font-size:14.5px; color:#CBD5E1;">精确 0.37297404 · vs 0.284 显著 +0.0890</div>
            </div>
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.18); border-radius:18px; padding:24px;">
              <div style="font-size:15px; color:#99F6E4; font-weight:700;">单核净室 B06 实测</div>
              <div style="font-size:44px; font-weight:800; color:#FFFFFF; margin:8px 0 4px;">110.5s</div>
              <div style="font-size:14.5px; color:#CBD5E1;">workers=1 · RSS 384.7 MiB · 异种子零差异</div>
            </div>
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.18); border-radius:18px; padding:24px;">
              <div style="font-size:15px; color:#99F6E4; font-weight:700;">附M 在线实采与推翻</div>
              <div style="font-size:44px; font-weight:800; color:#FFFFFF; margin:8px 0 4px;">28 / 10</div>
              <div style="font-size:14.5px; color:#CBD5E1;">28/25 在线交互 · 10/7 双向推翻（5打捞+5拦截）</div>
            </div>
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(251,191,36,0.40); border-radius:18px; padding:24px;">
              <div style="font-size:15px; color:#FDE68A; font-weight:700;">工业协同落地范式</div>
              <div style="font-size:44px; font-weight:800; color:#FBBF24; margin:8px 0 4px;">82.5%</div>
              <div style="font-size:14.5px; color:#CBD5E1;">高置信直通 + 17.5% 临界区 Copilot（δ=0.65）</div>
            </div>
          </div>

          <div style="display:flex; align-items:center; gap:24px; font-size:17px; color:#9FB3C8; margin-top:4px;">
            <span>参赛队伍：<strong style="color:#FFFFFF;">Monkey</strong>（1 人全栈）</span>
            <span>·</span>
            <span>冻结版本：<strong style="color:#99F6E4;" class="mono">m2-light-pair-p85-v1</strong></span>
            <span>·</span>
            <span>全量实据可复现 · P0-4/P0-5 零泄漏合规交付</span>
          </div>
        </div>
        """,
        "终版演示视频 · 1080p 30fps · 48kHz",
    )

    # S02: Asymmetric Cost Ledger & Drift Pain Points
    slides_html["S02"] = render_shell(
        "S02",
        1,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">业务痛点：4 倍不对称代价账本、冷启动新店与滞后漂移</h1>
          <span class="slide-tag">Day 0 零销量反馈 · 三重硬约束</span>
        </div>
        <div class="grid-2">
          <div class="card" style="display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div class="card-title"><span class="dot red"></span>官方不对称审核代价矩阵（错杀潜爆 = 4× 误放滞销）</div>
              <table class="clean" style="margin-bottom:22px;">
                <thead>
                  <tr><th>商品真实档位</th><th class="num">放行代价 COST_ALLOW</th><th class="num">驳回代价 COST_REJECT</th><th>核心业务后果</th></tr>
                </thead>
                <tbody>
                  <tr class="hl"><td><strong>S 档（超级爆款）</strong></td><td class="num" style="color:#065F46;">0</td><td class="num" style="color:#C53030; font-size:20px;"><strong>-12</strong></td><td>错杀损失极高（4× C档）</td></tr>
                  <tr class="hl"><td><strong>A 档（潜爆款）</strong></td><td class="num" style="color:#065F46;">0</td><td class="num" style="color:#C53030; font-size:20px;"><strong>-8</strong></td><td>错过核心增长单品</td></tr>
                  <tr><td><strong>B 档（平销款）</strong></td><td class="num">-2</td><td class="num">-2</td><td>放行/驳回中性平衡</td></tr>
                  <tr><td><strong>C 档（低销款）</strong></td><td class="num" style="color:#D97706;"><strong>-3</strong></td><td class="num" style="color:#065F46;">0</td><td>挤占流量池转化</td></tr>
                  <tr><td><strong>D 档（严重滞销）</strong></td><td class="num" style="color:#D97706;"><strong>-4</strong></td><td class="num" style="color:#065F46;">0</td><td>拖垮动销与库存周转</td></tr>
                </tbody>
              </table>
            </div>
            <div style="display:flex; flex-direction:column; gap:14px;">
              <div>
                <div style="display:flex; justify-content:space-between; font-size:15px; font-weight:700; margin-bottom:6px;">
                  <span style="color:#C53030;">错拒 S 档潜爆单品损失</span><span style="color:#C53030;">-12.0（最高风险）</span>
                </div>
                <div style="height:22px; background:#FEE2E2; border-radius:8px; overflow:hidden;">
                  <div style="width:100%; height:100%; background:linear-gradient(90deg,#DC2626,#EF4444);"></div>
                </div>
              </div>
              <div>
                <div style="display:flex; justify-content:space-between; font-size:15px; font-weight:700; margin-bottom:6px;">
                  <span style="color:#C53030;">错拒 A 档潜爆单品损失</span><span style="color:#C53030;">-8.0</span>
                </div>
                <div style="height:22px; background:#FEE2E2; border-radius:8px; overflow:hidden;">
                  <div style="width:66.7%; height:100%; background:linear-gradient(90deg,#E11D48,#F43F5E);"></div>
                </div>
              </div>
              <div>
                <div style="display:flex; justify-content:space-between; font-size:15px; font-weight:700; margin-bottom:6px;">
                  <span style="color:#B45309;">误放 C / D 档滞销品损失</span><span style="color:#B45309;">-3.0 / -4.0</span>
                </div>
                <div style="height:22px; background:#FEF3C7; border-radius:8px; overflow:hidden;">
                  <div style="width:33.3%; height:100%; background:linear-gradient(90deg,#D97706,#F59E0B);"></div>
                </div>
              </div>
            </div>
          </div>

          <div style="display:flex; flex-direction:column; gap:18px;">
            <div class="card" style="flex:1; border-left:6px solid #0E7C7B;">
              <div class="card-title"><span class="dot"></span>痛点 1 · 高占比冷启动新店特征失真</div>
              <div style="display:flex; align-items:baseline; gap:16px; margin-bottom:10px;">
                <span class="kpi-val teal">23.6% – 30.6%</span>
                <span style="font-size:17px; color:#486581; font-weight:700;">测试集无历史冷店商品（745–1,096 件）</span>
              </div>
              <p style="font-size:16px; color:#334E68; line-height:1.6;">
                四视图覆盖 437–646 家独立冷店。传统 GBDT 过度依赖店铺历史月表与编码，一旦遭遇冷店即退化为默认分裂，导致冷池排序 <span class="mono">cold_ndcg_adj</span> 塌陷。
              </p>
            </div>
            <div class="card" style="flex:1; border-left:6px solid #D97706;">
              <div class="card-title"><span class="dot amber"></span>痛点 2 · 店铺月表滞后与 B07 跨批漂移</div>
              <div style="display:flex; align-items:baseline; gap:16px; margin-bottom:10px;">
                <span class="kpi-val amber">Val-Lag2 / B07</span>
                <span style="font-size:17px; color:#486581; font-weight:700;">月表滞后回退 + 新店/新类目/缺趋势泛化</span>
              </div>
              <p style="font-size:16px; color:#334E68; line-height:1.6;">
                生产月度聚合表常滞后 1–2 个批次。我们在 <span class="mono">Val-Lag2</span> 锁定 B01–B04 物理字节不变、仅将 B05 快照退至 B04，并确立 <span class="mono">Score_CV = 0.3·Std + 0.7·Lag2</span>。
              </p>
            </div>
            <div class="card" style="flex:1; border-left:6px solid #102A43;">
              <div class="card-title"><span class="dot blue"></span>痛点 3 · 单核离线硬门禁与无护栏 LLM 风险</div>
              <div style="display:flex; align-items:baseline; gap:16px; margin-bottom:10px;">
                <span class="kpi-val navy">≤ 600s · ≤ 2 GB</span>
                <span style="font-size:17px; color:#486581; font-weight:700;">主赛题单核零外网 + 仅 6 白名单依赖</span>
              </div>
              <p style="font-size:16px; color:#334E68; line-height:1.6;">
                排除重型模型与线上调用；同时必须防止无概率校准的大模型直接接管审品引发低销品失控放行。
              </p>
            </div>
          </div>
        </div>
        """,
        "代价矩阵与时序防泄漏契约",
    )

    # S03: Bayesian Closed-Form Boundary U(x) >= 0
    slides_html["S03"] = render_shell(
        "S03",
        1,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">核心决策原理：贝叶斯最小期望损失闭式边界 U(x) ≥ 0</h1>
          <span class="slide-tag">零阈值超参 · 理论最优边际</span>
        </div>
        <div class="card" style="background:linear-gradient(135deg,#0F2740 0%,#163B59 100%); color:#FFFFFF; padding:30px 36px;">
          <div style="font-size:17px; color:#99F6E4; font-weight:700; margin-bottom:16px; letter-spacing:0.6px;">
            由双基座输出五档校准概率向量 p̂(x) = (p_S, p_A, p_B, p_C, p_D)，直接推导期望效用差：
          </div>
          <div style="display:grid; grid-template-columns:1fr 1fr; gap:20px; margin-bottom:22px;">
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.16); border-radius:12px; padding:16px 22px;">
              <div style="font-size:15px; color:#CBD5E1; margin-bottom:6px;">放行负期望损失 U_allow(x)</div>
              <div class="mono" style="font-size:24px; color:#FDE68A; font-weight:700;">− ( 2·p_B + 3·p_C + 4·p_D )</div>
            </div>
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.16); border-radius:12px; padding:16px 22px;">
              <div style="font-size:15px; color:#CBD5E1; margin-bottom:6px;">驳回负期望损失 U_reject(x)</div>
              <div class="mono" style="font-size:24px; color:#FCA5A5; font-weight:700;">− ( 12·p_S + 8·p_A + 2·p_B )</div>
            </div>
          </div>
          <div style="background:rgba(20,184,166,0.18); border:2px solid #2DD4BF; border-radius:14px; padding:22px 28px; display:flex; align-items:center; justify-content:space-between;">
            <div>
              <div style="font-size:15px; color:#99F6E4; font-weight:700; margin-bottom:6px;">闭式最优决策边界（p_B 项精确抵消）</div>
              <div class="mono" style="font-size:34px; font-weight:800; color:#FFFFFF;">
                U(x) = ΔU(x) = 12·p_S + 8·p_A − 3·p_C − 4·p_D ≥ 0
              </div>
            </div>
            <div style="text-align:right;">
              <div style="background:#10B981; color:#FFFFFF; font-size:20px; font-weight:800; padding:10px 22px; border-radius:10px;">≥ 0 ⇒ 放行</div>
              <div style="font-size:14px; color:#CBD5E1; margin-top:6px;">&lt; 0 ⇒ 驳回（零拟合阈值）</div>
            </div>
          </div>
        </div>

        <div class="grid-3" style="flex:1;">
          <div class="card" style="border-top:5px solid #0E7C7B; display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div class="card-title"><span class="dot"></span>全托管模式（公开榜 2,013 件）</div>
              <p style="font-size:16px; color:#334E68; line-height:1.6;">官方地板 100% 盲目放行；贝叶斯闭式解精准剔除 16.89% 高风险尾部低销款，放行率优化至 <strong>83.11%</strong>。</p>
            </div>
            <div class="badge green" style="align-self:flex-start;">剔除尾部冗余 · 守住爆品供给</div>
          </div>
          <div class="card" style="border-top:5px solid #D97706; display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div class="card-title"><span class="dot amber"></span>半托管模式（公开榜 558 件）</div>
              <p style="font-size:16px; color:#334E68; line-height:1.6;">官方地板 0% 一刀切驳回；闭式解在严控尾部低销前提下，仅精选放行 11 件高确信潜爆款（<strong>1.97%</strong>）。</p>
            </div>
            <div class="badge amber" style="align-self:flex-start;">严控尾部风险 · 精准点状放行</div>
          </div>
          <div class="card" style="border-top:5px solid #2563EB; display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div class="card-title"><span class="dot blue"></span>自运营模式（公开榜 429 件）</div>
              <p style="font-size:16px; color:#334E68; line-height:1.6;">官方地板 0% 全部错杀；闭式解成功打捞 <strong>91 件</strong>高潜自运营新品（<strong>21.21%</strong>），显著抬升决策增量至 +0.22。</p>
            </div>
            <div class="badge navy" style="align-self:flex-start;">高价值潜爆打捞 · 免搜参防过拟合</div>
          </div>
        </div>
        """,
        "H1 已证实闭式解显著优于分品类阈值",
    )

    # S04: light-pair-p85 Architecture (fig1)
    slides_html["S04"] = render_shell(
        "S04",
        2,
        False,
        f"""
        <div class="slide-head">
          <h1 class="slide-h1">冻结主模型 light-pair-p85：77 维双基座 × 59 列冷启动专家</h1>
          <span class="slide-tag">MODEL_VERSION: m2-light-pair-p85-v1</span>
        </div>
        <div class="chart-frame" style="flex:1; min-height:0;">
          {fig1}
        </div>
        <div class="strip-3">
          <div class="strip-box">
            <div class="strip-title">F1–F5 共 77 维前序无泄漏特征</div>
            <div class="strip-desc">层级平滑价格偏离 + 滞后安全月表 + 前序标签四矩 + 同批供需张力 + 全托管文本 OOF；按店 5 折 LGB+XGB 前序 LogLoss 定权。</div>
          </div>
          <div class="strip-box amber">
            <div class="strip-title">59 列 Shop-Masked 轻量冷启动专家</div>
            <div class="strip-desc">彻底屏蔽全部 18 列 F2 月表、店铺/供应商目标编码与冷店标志，强迫专家纯凭单品价格、素材与类目供需做潜爆排序（仅增 14.65s）。</div>
          </div>
          <div class="strip-box navy">
            <div class="strip-title">四象限固定路由 · 排序与决策解耦</div>
            <div class="strip-desc">纯冷 <strong>0.85</strong> / 未见有历史 0.30 / 已见无历史 0.20 / 已见有历史 0.15；<strong>仅混合排序期望增益分</strong>，不扰动双基座贝叶斯概率决策。</div>
          </div>
        </div>
        """,
        "图 1 复用自定稿方案报告高清矢量图",
    )

    # S05: Four-View Results & Val-Lag2 Robustness
    slides_html["S05"] = render_shell(
        "S05",
        2,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">官方四视图实测成绩：Score_CV 0.37297404 与抗滞后鲁棒性</h1>
          <span class="slide-tag">200 次按店聚类配对 Bootstrap 验证</span>
        </div>
        <div style="display:grid; grid-template-columns: 1.45fr 1fr; gap:22px; flex:1; min-height:0;">
          <div class="card" style="display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div class="card-title"><span class="dot"></span>冻结主模型 light-pair-p85 官方四视图全量指标</div>
              <table class="clean">
                <thead>
                  <tr>
                    <th>官方验证视图</th>
                    <th class="num">测试行 / 冷品</th>
                    <th class="num">macro_ndcg</th>
                    <th class="num">cold_ndcg</th>
                    <th class="num">decision_inc</th>
                    <th class="num">官方总分 total</th>
                  </tr>
                </thead>
                <tbody>
                  <tr class="hl">
                    <td><strong>Val-Std（B05 标准）</strong></td>
                    <td class="num">4,321 / 1,020</td>
                    <td class="num">0.4630</td>
                    <td class="num"><strong>0.5075</strong></td>
                    <td class="num">0.2210</td>
                    <td class="num" style="font-size:19px;"><strong>0.371551</strong></td>
                  </tr>
                  <tr class="hl">
                    <td><strong>Val-Lag2（B05 滞后）</strong></td>
                    <td class="num">4,321 / 1,020</td>
                    <td class="num">0.4687</td>
                    <td class="num"><strong>0.5075</strong></td>
                    <td class="num">0.2192</td>
                    <td class="num" style="font-size:19px;"><strong>0.373584</strong></td>
                  </tr>
                  <tr>
                    <td>Val-B03（早窗滚动）</td>
                    <td class="num">3,584 / 1,096</td>
                    <td class="num">0.3427</td>
                    <td class="num"><strong>0.5767</strong></td>
                    <td class="num">0.0477</td>
                    <td class="num">0.252741</td>
                  </tr>
                  <tr>
                    <td>Val-B04（早窗滚动）</td>
                    <td class="num">3,061 / 745</td>
                    <td class="num">0.3934</td>
                    <td class="num"><strong>0.4971</strong></td>
                    <td class="num">0.1353</td>
                    <td class="num">0.302607</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div style="background:#F0FDF4; border:1px solid #BBF7D0; border-radius:12px; padding:16px 20px;">
              <div style="font-size:16px; font-weight:800; color:#065F46; margin-bottom:6px;">
                抗滞后与 4/4 冷启动全正实证（附统计局限坦诚披露）
              </div>
              <p style="font-size:15px; color:#1E3A2F; line-height:1.55;">
                • <strong>Val-Lag2 月表滞后下总分反增 +0.0020</strong>（0.3736 vs 0.3716），单品与冷启动特征有效缓冲月表滞后冲击。<br>
                • <strong>全部 4/4 视图冷池 NDCG 一致正于 M1 与无专家双基座</strong>；受每窗 437–646 家独立冷店聚类方差限制，主窗冷池配对 95% CI 跨零（vs M1 <span class="mono">[-0.0333, +0.1094]</span>，vs 双基座 <span class="mono">[-0.0376, +0.0635]</span>），已如实披露。
              </p>
            </div>
          </div>

          <div style="display:flex; flex-direction:column; gap:16px;">
            <div class="card" style="background:linear-gradient(135deg,#0F2740,#143C54); color:#FFFFFF;">
              <div style="font-size:15px; color:#99F6E4; font-weight:700;">主窗加权总分 Score_CV = 0.3·Std + 0.7·Lag2</div>
              <div class="mono" style="font-size:48px; font-weight:800; color:#2DD4BF; margin:8px 0;">0.37297404</div>
              <div style="font-size:15px; color:#CBD5E1;">200 次按店 Bootstrap 95% CI：<span class="mono" style="color:#FFFFFF;">[0.3129, 0.4040]</span></div>
            </div>

            <div class="card" style="flex:1; display:flex; flex-direction:column; justify-content:space-between;">
              <div class="card-title"><span class="dot"></span>按店聚类配对显著性（下端均严格 &gt; 0）</div>
              <div style="display:flex; flex-direction:column; gap:14px;">
                <div style="padding:12px 16px; background:#F8FAFC; border-radius:10px; border-left:4px solid #0E7C7B;">
                  <div style="display:flex; justify-content:space-between; font-size:16px; font-weight:700;">
                    <span>vs 官方基线 (0.284)</span><span style="color:#0E7C7B;">+0.088974</span>
                  </div>
                  <div class="mono" style="font-size:14px; color:#486581; margin-top:4px;">95% CI: [+0.0289, +0.1200] · 显著通过</div>
                </div>
                <div style="padding:12px 16px; background:#F8FAFC; border-radius:10px; border-left:4px solid #0E7C7B;">
                  <div style="display:flex; justify-content:space-between; font-size:16px; font-weight:700;">
                    <span>vs M1 保底 (0.2701)</span><span style="color:#0E7C7B;">+0.102896</span>
                  </div>
                  <div class="mono" style="font-size:14px; color:#486581; margin-top:4px;">95% CI: [+0.0546, +0.1419] · 显著通过</div>
                </div>
                <div style="padding:12px 16px; background:#F8FAFC; border-radius:10px; border-left:4px solid #2563EB;">
                  <div style="display:flex; justify-content:space-between; font-size:16px; font-weight:700;">
                    <span>早窗均值 (B03/B04) vs M1</span><span style="color:#2563EB;">+0.033912</span>
                  </div>
                  <div class="mono" style="font-size:14px; color:#486581; margin-top:4px;">95% CI: [+0.0075, +0.0659] · 双早窗皆正</div>
                </div>
              </div>
            </div>
          </div>
        </div>
        """,
        "来源：data/experiments/m2/freeze/summary.json",
    )

    # S06: Single-Core Cleanroom 110s & Public Submission 59.1667%
    slides_html["S06"] = render_shell(
        "S06",
        2,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">单核净室 110s 实录与公开榜 59.1667% 放行结构</h1>
          <span class="slide-tag">dist/team_pkg.zip · 17 文件 20.6 KB · workers=1</span>
        </div>
        <div class="grid-2">
          <div class="terminal">
            <div class="term-bar">
              <span class="term-dot" style="background:#EF4444;"></span>
              <span class="term-dot" style="background:#F59E0B;"></span>
              <span class="term-dot" style="background:#10B981;"></span>
              <span style="margin-left:8px;">macOS sandbox-exec (断网只读 · workers=1 串行 7 次回放实录)</span>
            </div>
            <div class="term-body"><span class="t-dim">$</span> <span class="t-white">verify_sandbox.sh --pkg dist/team_pkg.zip --workers 1</span>
<span class="t-teal">[PROBE]</span> outbound=EPERM(blocked) · raw_data=READ_ONLY · hash()=0

<span class="t-white">1) B06 Public (3,000 rows) — 异种子确定性核验</span>
   PYTHONHASHSEED=<span class="t-amber">101</span>  wall=<span class="t-green">112.20s</span>  RSS=334.58 MiB  sha256=<span class="t-teal">c67ccf711f30ae1b...</span>
   PYTHONHASHSEED=<span class="t-amber">997</span>  wall=<span class="t-green">110.50s</span>  RSS=384.72 MiB  sha256=<span class="t-teal">c67ccf711f30ae1b...</span>
   <span class="t-green">✓ B06 SHA-256 逐字节完全一致</span> · validate_submission.py <span class="t-green">0 errors</span>

<span class="t-white">2) B05 Val-Std (4,321 rows) &amp; 三项防泄漏扰动</span>
   B05 (101 / 997)      wall=83.17s / 69.34s   <span class="t-green">✓ 双种子逐字节一致</span>
   B05-shuffle (AC-05)  wall=71.18s            <span class="t-green">✓ 按 item_id 对齐逐值一致</span>
   B05-future  (AC-06)  wall=68.91s            <span class="t-green">✓ 注入 B99 极端行零泄漏</span>
   B07-synth   (AC-07)  wall=112.29s           <span class="t-green">✓ 新店/新类目/缺趋势回退通过</span>

<span class="t-white">3) 资源安全余量（相对线上 600s / 2 GB 硬红线）</span>
   x86 1.8x–2.0x 折算: <span class="t-green">202s – 224.4s ≤ 600s</span> (余量 &gt; 62%)
   全 7 次峰值 RSS:    <span class="t-green">384.72 MiB / 2,048 MiB</span> (仅占 18.8%)</div>
          </div>

          <div class="card" style="display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div class="card-title"><span class="dot"></span>公开榜 submission_public.csv 跨模式放行重构</div>
              <div style="display:flex; gap:16px; margin-bottom:20px;">
                <div style="flex:1; background:#E6FFFA; border:1px solid #99F6E4; border-radius:12px; padding:16px 18px;">
                  <div style="font-size:14px; color:#0B4F4E; font-weight:700;">本方案总放行率（1,775 / 3,000）</div>
                  <div class="kpi-val teal" style="font-size:38px; margin-top:4px;">59.1667%</div>
                </div>
                <div style="flex:1; background:#F8FAFC; border:1px solid #D9E2EC; border-radius:12px; padding:16px 18px;">
                  <div style="font-size:14px; color:#486581; font-weight:700;">官方地板放行率（2,013 / 3,000）</div>
                  <div class="kpi-val navy" style="font-size:38px; margin-top:4px;">67.1000%</div>
                </div>
              </div>
              <table class="clean">
                <thead>
                  <tr><th>合作模式</th><th class="num">商品数</th><th class="num">本方案放行</th><th class="num">官方地板</th><th>策略解读</th></tr>
                </thead>
                <tbody>
                  <tr class="hl">
                    <td><strong>全托管</strong></td><td class="num">2,013</td>
                    <td class="num"><strong>1,673 (83.11%)</strong></td><td class="num">100.00%</td>
                    <td>剔除 16.89% 低质尾部</td>
                  </tr>
                  <tr>
                    <td><strong>半托管</strong></td><td class="num">558</td>
                    <td class="num"><strong>11 (1.97%)</strong></td><td class="num">0.00%</td>
                    <td>精选高确信头部款</td>
                  </tr>
                  <tr class="hl">
                    <td><strong>自运营</strong></td><td class="num">429</td>
                    <td class="num"><strong>91 (21.21%)</strong></td><td class="num">0.00%</td>
                    <td>打捞 91 件潜爆新品</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div style="background:#F8FAFC; border:1px solid #D9E2EC; border-radius:12px; padding:14px 18px; font-size:15px; color:#334E68; line-height:1.55;">
              <strong style="color:#102A43;">工程确定性铁证：</strong><span class="mono">dist/team_pkg.zip</span> 两次打包 <span class="mono">cmp</span> 逐字节一致（SHA-256 <span class="mono">8a7993ece1c9c15b...</span>），零内置 <span class="mono">hash()</span>，单文件 ≤ 233 行，10/10 历史受保护资产完好。
            </div>
          </div>
        </div>
        """,
        "AC-03 / AC-04 / AC-05 / AC-06 / AC-07 / AC-08 / AC-12 全通过",
    )

    # S07: Copilot Offline 0.568s + Open API Settings Security
    slides_html["S07"] = render_shell(
        "S07",
        3,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">附M Copilot：断网 0.568s 零密钥闭环与开放 API 安全设置</h1>
          <span class="slide-tag">纯 Python 标准库 · 零构建 · 零浏览器存储</span>
        </div>
        <div class="grid-2">
          <div style="display:flex; flex-direction:column; gap:18px;">
            <div class="terminal" style="flex:1;">
              <div class="term-bar">
                <span class="term-dot" style="background:#EF4444;"></span>
                <span class="term-dot" style="background:#F59E0B;"></span>
                <span class="term-dot" style="background:#10B981;"></span>
                <span style="margin-left:8px;">sandbox-exec 断网无密钥闭环 &amp; --self-check 4/4 实测</span>
              </div>
              <div class="term-body"><span class="t-dim">$</span> <span class="t-white">python3 copilot/cli.py --self-check</span>
<span class="t-green">✓</span> 双协议适配: chat_completions &amp; completions URL 归一化通过
<span class="t-green">✓</span> 401/超时兜底: 20.0s LLM / 4.76s&lt;5s 宏观自动降级
<span class="t-green">✓</span> 密钥脱敏: 无效凭据 401 回退 <span class="t-amber">Deterministic Replay Mode</span> (零回显)
<span class="t-green">✓</span> 防篡改与续审: SHA-256 链校验 + 重启断点续审通过
<span class="t-teal">Ran 4 tests in 27.691s — OK</span>

<span class="t-dim">$</span> <span class="t-white">sandbox-exec (禁外网 EPERM · 清空全部 API 环境变量)</span>
  Server (--offline 127.0.0.1) + CLI --case + --verify
  总耗时: <span class="t-green">0.568 秒</span> · 外网拦截 EPERM · 浏览器存储项 = <span class="t-green">0</span></div>
            </div>
            <div class="card" style="border-left:5px solid #0E7C7B; padding:16px 20px;">
              <div style="font-size:16.5px; font-weight:800; color:#102A43; margin-bottom:6px;">LLM 外发最小化白名单（P0-4 隐私隔离）</div>
              <div style="font-size:15px; color:#334E68; line-height:1.55;">
                在线追问仅外发 <strong>4 个枚举标签</strong>（<span class="mono">main_cate / style_theme / season_scene / region</span>），绝不发送商品 ID、原表行、用户自由追问原文或历史真值；所有数值反事实均在本地确定性重算。
              </div>
            </div>
          </div>

          <div class="card" style="background:#F8FAFC; border:2px solid #CBD5E1; display:flex; flex-direction:column; justify-content:space-between; padding:26px 30px;">
            <div>
              <div style="display:flex; justify-content:space-between; align-items:center; padding-bottom:14px; border-bottom:1px solid #D9E2EC; margin-bottom:16px;">
                <div>
                  <div style="font-size:22px; font-weight:800; color:#102A43;">模型设置（仅当前页面内存）</div>
                  <div style="font-size:13.5px; color:#627D98; margin-top:3px;">真实界面控件规格 · copilot/static/index.html</div>
                </div>
                <span class="badge green">零预填 · 零存储</span>
              </div>
              <p style="font-size:14.5px; color:#486581; margin-bottom:16px; line-height:1.5;">
                优先使用本页内存中的设置，零浏览器本地存储（<span class="mono">localStorage = 0 / sessionStorage = 0 / cookie = 0</span>）。留空字段自动读取服务进程环境变量。
              </p>
              <div style="display:flex; flex-direction:column; gap:13px;">
                <div>
                  <div style="font-size:14px; font-weight:700; color:#334E68; margin-bottom:5px;">Base URL（兼容任意 OpenAI 接口）</div>
                  <div style="background:#FFFFFF; border:1px solid #BCCCDC; border-radius:8px; padding:10px 14px; color:#829AB1; font-size:15px;">留空读取环境（零默认预填 URL）</div>
                </div>
                <div>
                  <div style="font-size:14px; font-weight:700; color:#334E68; margin-bottom:5px;">API Key（<span class="mono">type="password" autocomplete="new-password"</span>）</div>
                  <div style="background:#FFFFFF; border:1px solid #BCCCDC; border-radius:8px; padding:10px 14px; color:#829AB1; font-size:15px; display:flex; justify-content:space-between;">
                    <span>••••••••••••••••（输入即密码遮罩，永不落盘）</span>
                    <span class="badge navy" style="font-size:12px;">已遮罩</span>
                  </div>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:14px;">
                  <div>
                    <div style="font-size:14px; font-weight:700; color:#334E68; margin-bottom:5px;">Model</div>
                    <div style="background:#FFFFFF; border:1px solid #BCCCDC; border-radius:8px; padding:10px 14px; color:#829AB1; font-size:15px;">留空读取环境</div>
                  </div>
                  <div>
                    <div style="font-size:14px; font-weight:700; color:#334E68; margin-bottom:5px;">协议模式</div>
                    <div style="background:#FFFFFF; border:1px solid #BCCCDC; border-radius:8px; padding:10px 14px; color:#102A43; font-size:15px; font-weight:600;">chat_completions / completions</div>
                  </div>
                </div>
              </div>
            </div>
            <div style="display:flex; justify-content:space-between; align-items:center; padding-top:16px; border-top:1px solid #D9E2EC; margin-top:14px;">
              <div style="display:flex; gap:10px;">
                <span style="background:#102A43; color:#FFFFFF; padding:9px 18px; border-radius:8px; font-size:14.5px; font-weight:700;">应用到本页</span>
                <span style="background:#FFFFFF; border:1px solid #BCCCDC; color:#334E68; padding:9px 16px; border-radius:8px; font-size:14.5px; font-weight:600;">清除本页设置</span>
              </div>
              <span class="mono" style="font-size:13.5px; color:#0E7C7B; font-weight:700;">Host/Origin 严格校验 · 127.0.0.1</span>
            </div>
          </div>
        </div>
        """,
        "零密钥 · 零构建 · 零外部 CDN",
    )

    # S08: Real Web UI Screenshot & 28-Case Priority Queue
    slides_html["S08"] = render_shell(
        "S08",
        3,
        False,
        f"""
        <div class="slide-head">
          <h1 class="slide-h1">附M 真实脱敏 Web UI：28 案高冲突优先队列与双视图归因</h1>
          <span class="slide-tag">实拍截图 · dual_counter_ui.png（零真值盲审）</span>
        </div>
        <div style="display:grid; grid-template-columns: 1.72fr 1fr; gap:22px; flex:1; min-height:0;">
          <div style="background:#FFFFFF; border:2px solid #CBD5E1; border-radius:16px; overflow:hidden; display:flex; flex-direction:column; box-shadow:0 10px 28px rgba(16,42,67,0.10);">
            <div style="background:#1E293B; color:#CBD5E1; padding:8px 16px; font-size:13.5px; display:flex; align-items:center; justify-content:space-between;">
              <span>● ● ● &nbsp;&nbsp; <span class="mono">http://127.0.0.1:8765/</span> — 选品审核 Copilot (m2-light-pair-p85-v1)</span>
              <span style="color:#99F6E4; font-weight:700;">审前盲态 · 零真值泄漏</span>
            </div>
            <div style="flex:1; overflow:hidden; display:flex; align-items:flex-start; justify-content:center; background:#F1F5F9;">
              <img src="{ui_shot}" style="width:100%; height:100%; object-fit:contain; object-position:top center;" alt="Real Copilot UI">
            </div>
          </div>

          <div style="display:flex; flex-direction:column; gap:14px; justify-content:space-between;">
            <div class="card" style="padding:16px 20px; border-left:5px solid #0E7C7B;">
              <div style="font-size:17px; font-weight:800; color:#102A43; margin-bottom:5px;">① 顶栏实时双进度计数器</div>
              <p style="font-size:14.5px; color:#486581; line-height:1.5;">实时追踪 <span class="mono">live_human_api</span> 交互（目标 25）与双向推翻闭环（目标 7），强制隔离离线回放，杜绝刷数污染。</p>
            </div>
            <div class="card" style="padding:16px 20px; border-left:5px solid #D97706;">
              <div style="font-size:17px; font-weight:800; color:#102A43; margin-bottom:5px;">② 28 案零真值高冲突优先队列</div>
              <p style="font-size:14.5px; color:#486581; line-height:1.5;"><span class="mono">copilot/priority.py</span> 显式断言禁止任何真值/ID 入参，仅凭审前信号筛出 20 高冲突 + 8 中冲突，覆盖 5/5 品类与 3/3 模式。</p>
            </div>
            <div class="card" style="padding:16px 20px; border-left:5px solid #2563EB;">
              <div style="font-size:17px; font-weight:800; color:#102A43; margin-bottom:5px;">③ 双视图归因 + 四步晚揭晓</div>
              <p style="font-size:14.5px; color:#486581; line-height:1.5;">并列展示 Top-5 字段遮蔽反事实效用差与原生 <span class="mono">pred_contrib</span> 分档贡献；提交裁决与 R01–R12 落盘后方揭晓真值。</p>
            </div>
            <div class="card" style="padding:16px 20px; border-left:5px solid #059669;">
              <div style="font-size:17px; font-weight:800; color:#102A43; margin-bottom:5px;">④ 合规宏观直连（失败关闭）</div>
              <p style="font-size:14.5px; color:#486581; line-height:1.5;">仅直连中国政府网公开统计公报（<span class="mono">robots_ok=true</span>，<span class="mono">timeout=5s</span> 实测 4.76s）；统计局 404 与商务部拒爬均失败关闭留证。</p>
            </div>
          </div>
        </div>
        """,
        "真实离线界面截图 · 零原表行与敏感字段",
    )

    # S09: 28/25 Live Capture, 10/7 Bidirectional Reversals & Honest Disclosure
    slides_html["S09"] = render_shell(
        "S09",
        3,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">在线实采闭环：28/25 交互、10/7 双向推翻与诚实口径</h1>
          <span class="slide-tag">copilot/data/evidence_chain.jsonl · SHA-256 一键验签</span>
        </div>
        <div class="grid-2">
          <div class="terminal">
            <div class="term-bar">
              <span class="term-dot" style="background:#EF4444;"></span>
              <span class="term-dot" style="background:#F59E0B;"></span>
              <span class="term-dot" style="background:#10B981;"></span>
              <span style="margin-left:8px;">python3 copilot/cli.py --verify（公开固化证据链验签输出）</span>
            </div>
            <div class="term-body"><span class="t-dim">$</span> <span class="t-white">python3 copilot/cli.py --verify</span>
{
  "bundle_version": <span class="t-teal">"m2-light-pair-p85-v1"</span>,
  "evidence_file":  "copilot/data/evidence_chain.jsonl",
  "audit_records":  <span class="t-white">155</span>,
  "macro_records":  <span class="t-white">39</span>,   <span class="t-dim">// 36 成功 + 3 越界负向证据</span>
  "live_human_api": <span class="t-green">"28 / 25"</span>,
  "question_reversal_closures": <span class="t-green">"10 / 7"</span>,
  "reversal_breakdown": {
    "salvage_reject_to_allow": <span class="t-green">5</span>,  <span class="t-dim">// 正向打捞</span>
    "block_allow_to_reject":   <span class="t-amber">5</span>   <span class="t-dim">// 反向拦截</span>
  },
  "qwen_plus_live_calls": <span class="t-white">29</span>,  <span class="t-dim">// 100% HTTP 200 · 2,831 tokens</span>
  "last_audit_sha256": <span class="t-teal">"79e1e61ded7ee69ae89faca4df593b5f..."</span>,
  "p0_4_leak_hits": <span class="t-green">0</span>,
  "thresholds_met": <span class="t-green">true</span>
}</div>
          </div>

          <div style="display:flex; flex-direction:column; gap:16px; justify-content:space-between;">
            <div style="display:grid; grid-template-columns:1fr 1fr; gap:16px;">
              <div class="card" style="border-top:5px solid #0E7C7B;">
                <div style="font-size:15px; font-weight:700; color:#486581;">在线 live_human_api 交互</div>
                <div class="kpi-val teal" style="font-size:48px; margin:8px 0;">28 <span style="font-size:24px; color:#627D98;">/ 25</span></div>
                <div style="height:10px; background:#E2E8F0; border-radius:999px; overflow:hidden; margin-bottom:8px;">
                  <div style="width:100%; height:100%; background:#0E7C7B;"></div>
                </div>
                <div class="kpi-sub">29 次真实百炼 qwen-plus · 仅 2,831 tokens</div>
              </div>
              <div class="card" style="border-top:5px solid #059669;">
                <div style="font-size:15px; font-weight:700; color:#486581;">追问双向推翻闭环</div>
                <div class="kpi-val" style="color:#059669; font-size:48px; margin:8px 0;">10 <span style="font-size:24px; color:#627D98;">/ 7</span></div>
                <div style="height:10px; background:#E2E8F0; border-radius:999px; overflow:hidden; margin-bottom:8px;">
                  <div style="width:100%; height:100%; background:#059669;"></div>
                </div>
                <div class="kpi-sub">正向打捞 5 例 + 反向拦截 5 例</div>
              </div>
            </div>

            <div class="card" style="background:#FFFBEB; border:2px solid #F59E0B;">
              <div style="font-size:18px; font-weight:800; color:#92400E; margin-bottom:8px;">
                实采执行口径诚实声明（不虚构外部买手团队）
              </div>
              <p style="font-size:15.5px; color:#78350F; line-height:1.6;">
                • <strong>第 1 案（CASE-007）</strong>：由参赛选手本人在真实 Web UI 亲自完成双追问与打捞裁决；<br>
                • <strong>第 2–28 案</strong>：经选手明确授权，由浏览器代理在真实 Web UI 执行全盲态实时多轮交互，并由选手逐案复核推翻结果与哈希链；<br>
                • <strong>严格分列隔离</strong>：40/40 分歧机制全覆盖与 200 样本 H2 盲测独立归档，<span class="mono">live_human_api</span> 计数恒为 0。
              </p>
            </div>

            <div class="card" style="padding:14px 20px; display:flex; justify-content:space-between; align-items:center;">
              <span style="font-size:15px; font-weight:700; color:#102A43;">10 条推翻案例索引</span>
              <span class="mono" style="font-size:13.5px; color:#0E7C7B; font-weight:700;">打捞: 007/031/036/038/020 &nbsp;|&nbsp; 拦截: 010/017/024/027/004</span>
            </div>
          </div>
        </div>
        """,
        "155 条审计 + 39 条宏观全链路防篡改",
    )

    # S10: Three-Case Walkthrough (CASE-007 / CASE-020 / CASE-024)
    slides_html["S10"] = render_shell(
        "S10",
        3,
        False,
        """
        <div class="slide-head">
          <h1 class="slide-h1">双向推翻三案脱敏走读：正向打捞 × 反向拦截</h1>
          <span class="slide-tag">零原表 ID · 零真值泄漏 · 全链路 SHA-256 留痕</span>
        </div>
        <div class="grid-3" style="flex:1;">
          <div class="card" style="border-top:6px solid #059669; display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
                <span class="mono" style="font-size:26px; font-weight:800; color:#102A43;">CASE-007</span>
                <span class="badge green">正向打捞 · 驳回→放行</span>
              </div>
              <div style="font-size:15px; color:#486581; margin-bottom:16px; font-weight:600;">
                运动玩具 · 全托管 · 选手本人 Web UI 完成
              </div>
              <div style="background:#F0FDF4; border:1px solid #BBF7D0; border-radius:12px; padding:14px 16px; margin-bottom:14px;">
                <div style="font-size:13.5px; color:#065F46; font-weight:700;">反事实 + 宏观边际演化</div>
                <div class="mono" style="font-size:21px; font-weight:800; color:#065F46; margin-top:6px;">
                  -0.391 → -0.018 → +0.132
                </div>
                <div style="font-size:13.5px; color:#1E3A2F; margin-top:4px;">原始边际 → 遮蔽店铺历史 → 叠加宏观 +0.150</div>
              </div>
              <p style="font-size:15px; color:#334E68; line-height:1.6;">
                <strong>关键冲突</strong>：单品素材完备，但受「关注与在售规模差 (-0.372)」店铺先验拖累被模型初荐驳回。<br>
                <strong>追问核验</strong>：选手发起双追问（退货风险 + 遮蔽店铺反事实），结合中国政府网公报「体育娱乐用品类增长 <strong>+15.7%</strong>」，以 <strong>R02</strong> 正向打捞放行。
              </p>
            </div>
            <div style="padding-top:12px; border-top:1px solid #E4EBF2; font-size:13px; color:#627D98;" class="mono">
              审计 sha256: 2d2b5f3feb628f90 · 194 tokens
            </div>
          </div>

          <div class="card" style="border-top:6px solid #0E7C7B; display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
                <span class="mono" style="font-size:26px; font-weight:800; color:#102A43;">CASE-020</span>
                <span class="badge green">正向打捞 · 驳回→放行</span>
              </div>
              <div style="font-size:15px; color:#486581; margin-bottom:16px; font-weight:600;">
                服饰鞋包 · 半托管 · 授权代理实采+复核
              </div>
              <div style="background:#E6FFFA; border:1px solid #99F6E4; border-radius:12px; padding:14px 16px; margin-bottom:14px;">
                <div style="font-size:13.5px; color:#0B4F4E; font-weight:700;">遮蔽店铺先验反事实重算</div>
                <div class="mono" style="font-size:21px; font-weight:800; color:#0B4F4E; margin-top:6px;">
                  -2.302 → -1.471 (+0.831)
                </div>
                <div style="font-size:13.5px; color:#134E4A; margin-top:4px;">剔除店铺历史后负边际大幅收敛</div>
              </div>
              <p style="font-size:15px; color:#334E68; line-height:1.6;">
                <strong>关键冲突</strong>：半托管模式先验偏严格导致原始边际深负，模型直接初荐驳回。<br>
                <strong>追问核验</strong>：触发「遮蔽店铺历史」反事实追问发现单品本身负压显著收窄，叠加服装鞋帽针纺织品类公报增幅 <strong>+3.2%</strong> 与单品定价复核，按 <strong>R06</strong> 正向打捞放行。
              </p>
            </div>
            <div style="padding-top:12px; border-top:1px solid #E4EBF2; font-size:13px; color:#627D98;" class="mono">
              审计 sha256: b2dda3d858ec8246 · 98 tokens
            </div>
          </div>

          <div class="card" style="border-top:6px solid #DC2626; display:flex; flex-direction:column; justify-content:space-between;">
            <div>
              <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
                <span class="mono" style="font-size:26px; font-weight:800; color:#102A43;">CASE-024</span>
                <span class="badge red">反向拦截 · 放行→驳回</span>
              </div>
              <div style="font-size:15px; color:#486581; margin-bottom:16px; font-weight:600;">
                服饰鞋包 · 自运营 · 授权代理实采+复核
              </div>
              <div style="background:#FEF2F2; border:1px solid #FECACA; border-radius:12px; padding:14px 16px; margin-bottom:14px;">
                <div style="font-size:13.5px; color:#991B1B; font-weight:700;">高分看涨 × 图文素材缺失风险</div>
                <div class="mono" style="font-size:21px; font-weight:800; color:#991B1B; margin-top:6px;">
                  原始 ΔU = +2.116 → 驳回
                </div>
                <div style="font-size:13.5px; color:#7F1D1D; margin-top:4px;">防止高分模型放行低质高退货隐患品</div>
              </div>
              <p style="font-size:15px; color:#334E68; line-height:1.6;">
                <strong>关键冲突</strong>：内源模型强看涨并初荐放行，但审前优先队列高亮「模型看涨 × 图文素材未完备」风险。<br>
                <strong>追问核验</strong>：发起退货/评分风险追问确认详情页素材缺失存在履约退货隐患，买手果断按 <strong>R01</strong> 反向拦截，体现人机互补价值。
              </p>
            </div>
            <div style="padding-top:12px; border-top:1px solid #E4EBF2; font-size:13px; color:#627D98;" class="mono">
              审计 sha256: 612f58fb120f2eeb · 98 tokens
            </div>
          </div>
        </div>
        """,
        "完整 28 案明细见 docs/evidence_index.md",
    )

    # S11: Negative Ablations, p85 Freeze & H1 Proof (fig2)
    slides_html["S11"] = render_shell(
        "S11",
        4,
        False,
        f"""
        <div class="slide-head">
          <h1 class="slide-h1">不堆砌、敢证伪：负向消融裁撤、p85 冻结与 H1 贝叶斯最优</h1>
          <span class="slide-tag">31 条不可改写消融账本 · 严格数据驱动裁决</span>
        </div>
        <div class="chart-frame" style="flex:1; min-height:0;">
          {fig2}
        </div>
        <div class="strip-3">
          <div class="strip-box red">
            <div class="strip-title">三项负增益/超时分支果断裁撤</div>
            <div class="strip-desc">分组 LambdaRank (<strong>-0.0029</strong>)、主营尺度对齐 (<strong>-0.0045</strong>)、重专家+单批校准 (<strong>-0.0023 且 B06 281.5s 超限</strong>) 保留源码留证，冻结配置全部禁用。</div>
          </div>
          <div class="strip-box amber">
            <div class="strip-title">p50 过拟合弃用 → p85 4/4 全正冻结</div>
            <div class="strip-desc">B04 折选 p50 在两主窗冷池跌至 0.4868 (-0.0085)；常量 <strong>0.85</strong> 在 Score_CV 与 4/4 冷池居首并严格支配纯专家 1.00。</div>
          </div>
          <div class="strip-box">
            <div class="strip-title">H1 定量证伪：免超参贝叶斯闭式最优</div>
            <div class="strip-desc">Val-Std / Val-Lag2 决策增量 <strong>0.2115 / 0.2175</strong>，显著击败分品类排序阈值（0.1406 / 0.1357，CI 下端 +0.019 / +0.028 &gt; 0）。</div>
          </div>
        </div>
        """,
        "图 2 复用自定稿方案报告高清矢量图",
    )

    # S12: H2 200-Sample Real qwen-plus Blind Test (fig3)
    slides_html["S12"] = render_shell(
        "S12",
        4,
        False,
        f"""
        <div class="slide-head">
          <h1 class="slide-h1">H2 200 样本真实 qwen-plus 盲测：先封存、诚实证伪与护栏边界</h1>
          <span class="slide-tag">seal.json 先于真值 · 130,124 tokens · 4,000 次按店 Bootstrap</span>
        </div>
        <div class="chart-frame" style="flex:1; min-height:0;">
          {fig3}
        </div>
        <div class="strip-3">
          <div class="strip-box red">
            <div class="strip-title">协议主检验 δ=0.15 诚实证伪</div>
            <div class="strip-desc"><strong>supports_h2 = false</strong>（前序总损 221→224）：年度公报 4 类目皆正增长，直接叠加自动翻牌实为单边放松偏置，仅适合作为买手上下文。</div>
          </div>
          <div class="strip-box amber">
            <div class="strip-title">无护栏 LLM 全量接管失控（总损 306）</div>
            <div class="strip-desc">劣于纯模型 <strong>298</strong>（+8），B01 失血 +20，全部三层 C/D 误放恶化（41 vs 34），<strong>D 档严重滞销误放翻倍至 5 条</strong>。</div>
          </div>
          <div class="strip-box">
            <div class="strip-title">δ=0.65 护栏压至最低总损 276（前序 196）</div>
            <div class="strip-desc">仅 17.5% 临界区介入，S/A 挽回升至 <strong>88.4%</strong>、D 档稳锁 2 条；按店 CI 跨零（[-0.077, +0.327]），<strong>如实不宣称统计显著</strong>。</div>
          </div>
        </div>
        """,
        "图 3 复用自定稿方案报告高清矢量图",
    )

    # S13: 82.5% + 17.5% Industrial ROI (fig4)
    slides_html["S13"] = render_shell(
        "S13",
        4,
        False,
        f"""
        <div class="slide-head">
          <h1 class="slide-h1">工业落地 ROI：82.5% 机审直通 + 17.5% 临界区 Copilot</h1>
          <span class="slide-tag">按跨境快时尚日均 10,000 SKU 上新测算</span>
        </div>
        <div class="chart-frame" style="flex:1; min-height:0;">
          {fig4}
        </div>
        <div class="strip-3">
          <div class="strip-box">
            <div class="strip-title">82.5% 高置信样本全自动直通</div>
            <div class="strip-desc">冻结主模型 <span class="mono">light-pair-p85</span> 锁定 |ΔU| ≥ 0.65 区间（8,250 件/日），单核批推万品仅 ~6 分钟，零 API 费用、零外网依赖。</div>
          </div>
          <div class="strip-box amber">
            <div class="strip-title">17.5% 临界区精准投入买手与 LLM</div>
            <div class="strip-desc">仅 1,750 件/日进入 Copilot 工作台，较全人工节省 <strong>82.5% 审核工时</strong>，较无护栏 LLM 节省 <strong>82.5% Token 算力</strong>（单日 API 仅数元级）。</div>
          </div>
          <div class="strip-box navy">
            <div class="strip-title">风控底线 + 可审计演进闭环</div>
            <div class="strip-desc">D 档严重误放压回基线（2/200），支持企业私有化大模型与细粒度周度趋势无缝接入，R01–R12 理由码反哺下期迭代。</div>
          </div>
        </div>
        """,
        "图 4 复用自定稿方案报告高清矢量图",
    )

    # S14: Dark Hero Closing — 5-Minute Repro & Compliance
    slides_html["S14"] = render_shell(
        "S14",
        5,
        True,
        """
        <div style="display:flex; align-items:baseline; justify-content:space-between;">
          <h1 style="font-size:40px; font-weight:800; color:#FFFFFF;">5 分钟零密钥一键复现 · 团队交付与 P0-4/P0-5 合规声明</h1>
          <span style="background:rgba(16,185,129,0.22); border:1px solid #34D399; color:#A7F3D0; padding:7px 18px; border-radius:999px; font-size:16px; font-weight:700;">
            AC-01 ~ AC-23 全量核验就绪
          </span>
        </div>

        <div class="grid-2" style="margin-top:4px;">
          <div class="terminal" style="border-color:rgba(45,212,191,0.40);">
            <div class="term-bar" style="background:#0E2338;">
              <span class="term-dot" style="background:#EF4444;"></span>
              <span class="term-dot" style="background:#F59E0B;"></span>
              <span class="term-dot" style="background:#10B981;"></span>
              <span style="margin-left:8px;">5 分钟零密钥一键复现命令（无需 API Key / 无需外网）</span>
            </div>
            <div class="term-body" style="font-size:15.5px; line-height:1.72;"><span class="t-dim"># 1. 环境校验与主赛题单核离线推理（B06 约 110–112s，确定性种子）</span>
<span class="t-teal">$</span> .venv39/bin/python -B scripts/check_env.py
<span class="t-teal">$</span> PYTHONHASHSEED=101 .venv39/bin/python -B predict.py \\
    --data-dir &lt;官方数据目录&gt; --out /tmp/submission_public.csv

<span class="t-dim"># 2. 附M 公开固化证据链验签（28/25 交互 · 10/7 推翻 · thresholds_met: true）</span>
<span class="t-teal">$</span> python3 copilot/cli.py --verify

<span class="t-dim"># 3. 双协议 / 401脱敏 / 超时 / 防篡改 4/4 自检与离线工作台启动</span>
<span class="t-teal">$</span> python3 copilot/cli.py --self-check
<span class="t-teal">$</span> python3 copilot/server.py --port 8765 --offline

<span class="t-dim"># 4. 净室保密审计（工作树 + git log --all 全扫描，退出 0）</span>
<span class="t-teal">$</span> bash scripts/audit_repo_clean.sh</div>
          </div>

          <div style="display:flex; flex-direction:column; gap:18px; justify-content:space-between;">
            <div style="background:rgba(255,255,255,0.08); border:1px solid rgba(255,255,255,0.18); border-radius:16px; padding:22px 26px;">
              <div style="font-size:18px; font-weight:800; color:#2DD4BF; margin-bottom:12px;">核心交付矩阵（队伍：Monkey · 1 人全栈）</div>
              <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px 18px; font-size:15.5px; color:#E2E8F0; line-height:1.55;">
                <div>• <span class="mono" style="color:#FFFFFF;">dist/team_pkg.zip</span> (20.6 KB)</div>
                <div>• <span class="mono" style="color:#FFFFFF;">submission_public.csv</span> (0 错)</div>
                <div>• <span class="mono" style="color:#FFFFFF;">docs/O1_方案报告.pdf</span> (9 页)</div>
                <div>• <span class="mono" style="color:#FFFFFF;">docs/AI协作记录.pdf</span> (3 页)</div>
                <div>• 附M 五件套 + 固化哈希链</div>
                <div>• <span class="mono" style="color:#FFFFFF;">video/O1_demo_video.mp4</span></div>
              </div>
            </div>

            <div style="background:rgba(16,185,129,0.13); border:1px solid rgba(52,211,153,0.45); border-radius:16px; padding:22px 26px;">
              <div style="font-size:18px; font-weight:800; color:#6EE7B7; margin-bottom:10px;">P0-4 / P0-5 合规与零泄漏声明</div>
              <p style="font-size:15.5px; color:#E2E8F0; line-height:1.65;">
                ✓ <strong>零官方原表与预测 CSV 入库</strong> · 零训练模型权重二进制<br>
                ✓ <strong>零 API Key / 令牌 / 凭据残留</strong> · 浏览器零本地存储<br>
                ✓ <strong>零真实姓名 / 手机号 / 学号 / 邮箱等个人隐私</strong><br>
                ✓ <strong>全口径真实披露</strong>：冷池/H2 统计边界与 28 案实采授权口径
              </p>
            </div>

            <div style="text-align:right; font-size:26px; font-weight:800; color:#FFFFFF; padding-right:8px;">
              感谢各位评委审阅 · SHEIN O1 队伍 <span style="color:#2DD4BF;">Monkey</span>
            </div>
          </div>
        </div>
        """,
        "敬请评委审阅 · 零密钥净室可复现",
    )

    rendered: List[Path] = []
    for sid, html_str in slides_html.items():
        html_path = HTML_DIR / f"{sid}.html"
        png_path = PNG_DIR / f"{sid}.png"
        html_path.write_text(html_str, encoding="utf-8")
        cmd = [
            str(CHROME),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            "--window-size=1920,1080",
            f"--screenshot={png_path}",
            html_path.resolve().as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        rendered.append(png_path)
        print(f"[SLIDE] Rendered {png_path.name}", flush=True)
    return rendered


if __name__ == "__main__":
    build_all_slides()
