#!/usr/bin/env python3
"""Generate crisp, publication-grade vector SVG figures for M4 O1 report from verified metrics."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "logs" / "m4_assets"

FONT = "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', -apple-system, sans-serif"
MONO = "'Menlo', 'SF Mono', 'Consolas', monospace"

# Palette: Deep Navy + Slate + Teal + Coral Accent + Soft Neutral
NAVY = "#102A43"
NAVY_MID = "#243B53"
SLATE = "#486581"
MUTED = "#627D98"
BORDER = "#D9E2EC"
BG_LIGHT = "#F7F9FC"
TEAL = "#0E7C7B"
TEAL_LIGHT = "#E6F4F4"
BLUE = "#2563EB"
BLUE_LIGHT = "#EFF6FF"
AMBER = "#D97706"
AMBER_LIGHT = "#FEF3C7"
CORAL = "#DC2626"
CORAL_LIGHT = "#FEF2F2"
GREEN = "#15803D"
GREEN_LIGHT = "#ECFDF5"
GRAY_BAR = "#94A3B8"


def _svg_wrap(w, h, body):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="font-family:{FONT};background:#FFFFFF;">
  <defs>
    <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="{SLATE}"/>
    </marker>
    <marker id="arr-teal" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="{TEAL}"/>
    </marker>
    <marker id="arr-amber" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="{AMBER}"/>
    </marker>
  </defs>
{body}
</svg>
'''


def _box(x, y, w, h, title, lines, fill="#FFFFFF", stroke=BORDER, title_color=NAVY, badge=None, badge_fill=TEAL):
    out = [
        f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="{fill}" stroke="{stroke}" stroke-width="1.3"/>',
        f'  <text x="{x+11}" y="{y+20}" font-size="11.5" font-weight="700" fill="{title_color}">{title}</text>',
    ]
    if badge:
        bw = max(46, len(badge) * 8 + 14)
        out.append(f'  <rect x="{x+w-bw-8}" y="{y+7}" width="{bw}" height="17" rx="8.5" fill="{badge_fill}"/>')
        out.append(f'  <text x="{x+w-bw/2-8}" y="{y+19}" text-anchor="middle" font-size="9" font-weight="600" fill="#FFFFFF">{badge}</text>')
    yy = y + 36
    for ln in lines:
        out.append(f'  <text x="{x+11}" y="{yy}" font-size="9.6" fill="{NAVY_MID}">{ln}</text>')
        yy += 14.5
    return "\n".join(out)


def build_fig1_architecture():
    w, h = 920, 415
    parts = [
        f'  <rect x="1" y="1" width="{w-2}" height="{h-2}" rx="8" fill="#FFFFFF" stroke="{BORDER}" stroke-width="1"/>',
        # Top Banner: Offline frozen main track
        f'  <rect x="14" y="12" width="892" height="218" rx="8" fill="{BG_LIGHT}" stroke="#CBD5E1" stroke-width="1.2"/>',
        f'  <rect x="24" y="20" width="295" height="22" rx="4" fill="{NAVY}"/>',
        f'  <text x="34" y="35" font-size="10.8" font-weight="700" fill="#FFFFFF">主赛题离线冻结管线 · m2-light-pair-p85-v1（零外网）</text>',
        f'  <text x="330" y="35" font-size="9.5" fill="{SLATE}">Python 3.9.6 + 6 白名单包 ｜ 单核 B06 110.5–112.2s ｜ RSS 384.7 MiB ｜ 双种子逐字节一致</text>',
    ]
    # Boxes in Row 1 (Main track)
    parts.append(_box(24, 52, 165, 164, "1. 严格时点数据输入", [
        "• 商品上架日静态表",
        "• 店铺月表（防滞后快照）",
        "• 类目趋势月表（≤上架）",
        "• 仅前序批次标签（B01零泄）",
        "───────────",
        "F1–F5 共 77 列稠密特征",
        "• 价格层级平滑 + 文本OOF",
        "• 店铺/供应商前序4矩支持度",
    ], fill="#FFFFFF", stroke="#94A3B8"))

    parts.append(_box(212, 52, 200, 76, "2A. 全特征双基座", [
        "• 按店 5 折 LightGBM + XGBoost",
        "• 前序时间折 LogLoss 定权融合",
        "• 输出 calibrated 5 档概率 P(S..D)",
    ], fill=BLUE_LIGHT, stroke=BLUE, title_color=NAVY, badge="77列", badge_fill=BLUE))

    parts.append(_box(212, 140, 200, 76, "2B. Shop-Masked 专家", [
        "• 严格屏蔽 F2/店铺与供应商编码",
        "• 仅留 59 列单品/类目/文本特征",
        "• 按店 5 折轻量 LGB (60轮/63bin)",
    ], fill=TEAL_LIGHT, stroke=TEAL, title_color=NAVY, badge="59列", badge_fill=TEAL))

    parts.append(_box(436, 52, 224, 76, "3A. 贝叶斯闭式决策", [
        "• COST_ALLOW = (0, 0, 2, 3, 4)",
        "• COST_REJECT = (12, 8, 2, 0, 0)",
        "• ΔU(x) = E[Reject] - E[Allow] ≥ 0",
    ], fill="#FFFFFF", stroke=BLUE, title_color=NAVY, badge="免搜参", badge_fill=BLUE))

    parts.append(_box(436, 140, 224, 76, "3B. 四象限固定路由", [
        "• 纯冷(未见无历史): 0.85 专家 + 0.15 双基座",
        "• 未见有历史 0.30 ｜ 已见无历史 0.20",
        "• 已见有历史 0.15（仅混排序分，不改决策）",
    ], fill="#FFFFFF", stroke=TEAL, title_color=NAVY, badge="p85固化", badge_fill=TEAL))

    parts.append(_box(684, 52, 210, 164, "4. 主赛题终评交付输出", [
        "• Score_CV = 0.37297404",
        "  (vs 0.284 +0.0890, CI下端>0)",
        "• 4/4 视图冷池一致正于 M1/双基座",
        "• 公开榜放行率 59.17% (1775/3000)",
        "───────────",
        "【负向消融已裁撤（源码保留）】",
        "× LambdaRank (-0.0029)",
        "× 主营对齐 (-0.0045) × 单批校准",
    ], fill=GREEN_LIGHT, stroke=GREEN, title_color=NAVY, badge="已冻结", badge_fill=GREEN))

    # Arrows top lane
    arrows_top = [
        (189, 90, 210, 90, "arr"),
        (189, 178, 210, 178, "arr-teal"),
        (412, 90, 434, 90, "arr"),
        (412, 110, 434, 160, "arr"),
        (412, 178, 434, 178, "arr-teal"),
        (660, 90, 682, 90, "arr"),
        (660, 178, 682, 178, "arr-teal"),
    ]
    for x1, y1, x2, y2, mk in arrows_top:
        col = TEAL if mk == "arr-teal" else SLATE
        parts.append(f'  <line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="1.5" marker-end="url(#{mk})"/>')

    # Bottom Banner: Appendix M Human-AI Guardrail Copilot
    parts.append(f'  <rect x="14" y="244" width="892" height="158" rx="8" fill="#FFFDF7" stroke="#F59E0B" stroke-width="1.2" stroke-dasharray="5,3"/>')
    parts.append(f'  <rect x="24" y="252" width="350" height="22" rx="4" fill="{AMBER}"/>')
    parts.append(f'  <text x="34" y="267" font-size="10.8" font-weight="700" fill="#FFFFFF">附M 工业级人机协同分流 · 选品审核 Copilot（物理隔离）</text>')
    parts.append(f'  <text x="385" y="267" font-size="9.5" fill="#92400E">绝不接入主赛题提交包 ｜ 仅消费冻结概率与脱敏归因 ｜ 零密钥/零外发ID/127.0.0.1</text>')

    parts.append(_box(24, 284, 198, 106, "贝叶斯护栏分流器", [
        "输入：冻结 p85 边际 |ΔU(x)|",
        "• 高置信区 |ΔU| ≥ 0.65",
        "  → 82.5% (165/200) 机审直通",
        "• 临界冲突区 |ΔU| < 0.65",
        "  → 17.5% (35/200) 路由 Copilot",
    ], fill=AMBER_LIGHT, stroke=AMBER, title_color="#92400E", badge="δ=0.65", badge_fill=AMBER))

    parts.append(_box(244, 284, 200, 106, "高置信直通 (82.5%)", [
        "• 锁定冻结 p85 概率决策边界",
        "• 彻底阻断无护栏 LLM 乐观偏置",
        "• H2 实证：D 档严重滞销误放",
        "  稳锁 2 例（无护栏 LLM 飙至 5）",
        "• 零 API 耗时与零人工审核负载",
    ], fill="#FFFFFF", stroke=GREEN, title_color=GREEN, badge="稳控下界", badge_fill=GREEN))

    parts.append(_box(466, 284, 210, 106, "临界 Copilot (17.5%)", [
        "• 28 案高冲突盲审队列（零真值）",
        "• 遮蔽反事实 + 原生 pred_contrib",
        "• 大陆直连宏观（robots_ok, <5s）",
        "• 百炼 qwen-plus（仅发4枚举标签）",
        "• 断网/401 自动降级离线回放",
    ], fill="#FFFFFF", stroke=TEAL, title_color=TEAL, badge="人机闭环", badge_fill=TEAL))

    parts.append(_box(698, 284, 196, 106, "实采证据链与 H2 边界", [
        "• 28/25 live_human_api 交互",
        "• 10/7 双向推翻（5打捞+5拦截）",
        "• 155审计+39宏观 SHA-256 验签",
        "• H2(δ=0.65) 总损 276（全量最低）",
        "• H2(δ=0.15) 宏观直调诚实证伪",
    ], fill=TEAL_LIGHT, stroke=TEAL, title_color=NAVY, badge="已验签", badge_fill=NAVY))

    # Connector from Main decision to Guardrail
    parts.append(f'  <path d="M 548 128 L 548 236 L 123 236 L 123 282" fill="none" stroke="{AMBER}" stroke-width="1.5" stroke-dasharray="4,2" marker-end="url(#arr-amber)"/>')
    parts.append(f'  <line x1="222" y1="337" x2="242" y2="337" stroke="{SLATE}" stroke-width="1.5" marker-end="url(#arr)"/>')
    parts.append(f'  <path d="M 222 365 L 233 365 L 233 396 L 455 396 L 455 337 L 464 337" fill="none" stroke="{TEAL}" stroke-width="1.5" marker-end="url(#arr-teal)"/>')
    parts.append(f'  <line x1="676" y1="337" x2="696" y2="337" stroke="{TEAL}" stroke-width="1.5" marker-end="url(#arr-teal)"/>')

    return _svg_wrap(w, h, "\n".join(parts))


def build_fig2_ablation_and_sensitivity():
    w, h = 920, 345
    parts = [
        f'  <rect x="1" y="1" width="{w-2}" height="{h-2}" rx="8" fill="#FFFFFF" stroke="{BORDER}" stroke-width="1"/>',
    ]

    # Left panel: Score_CV ablation trajectory (x: 20..470)
    parts.append(f'  <text x="24" y="26" font-size="12" font-weight="700" fill="{NAVY}">(a) 主窗 Score_CV 演进与负向消融裁撤实证</text>')
    parts.append(f'  <text x="24" y="42" font-size="9.2" fill="{MUTED}">Score_CV = 0.3×Val-Std + 0.7×Val-Lag2；红色为负增益裁撤分支，绿色为正式冻结版</text>')

    items = [
        ("M1 保底 (15静态)", 0.2701, GRAY_BAR, ""),
        ("官方基线参考", 0.2840, "#64748B", "参考线"),
        ("F3 历史候补(已废)", 0.3376, "#94A3B8", "CI下端<0.284"),
        ("F1-F5 LGB+XGB", 0.3637, BLUE, "77列双基座"),
        ("+ LambdaRank", 0.3608, CORAL, "-0.0029 裁撤"),
        ("+ 主营类目对齐", 0.3563, CORAL, "-0.0045 裁撤"),
        ("+ 单批温度校准", 0.3615, CORAL, "耗时281s 裁撤"),
        ("冻结 p85 (0.85)", 0.3730, TEAL, "+0.0890 vs 基线"),
    ]
    x0, bar_max = 148, 250
    v_min, v_max = 0.24, 0.415
    def sx(v):
        return x0 + (v - v_min) / (v_max - v_min) * bar_max

    # Gridlines
    for gv in [0.25, 0.284, 0.32, 0.36, 0.40]:
        gx = sx(gv)
        dash = 'stroke-dasharray="3,2"' if gv == 0.284 else ''
        gcol = CORAL if gv == 0.284 else "#E2E8F0"
        parts.append(f'  <line x1="{gx:.1f}" y1="54" x2="{gx:.1f}" y2="305" stroke="{gcol}" stroke-width="{1.2 if gv==0.284 else 0.8}" {dash}/>')
        lbl = "0.284" if gv == 0.284 else f"{gv:.2f}"
        parts.append(f'  <text x="{gx:.1f}" y="320" text-anchor="middle" font-size="8.8" fill="{CORAL if gv==0.284 else MUTED}">{lbl}</text>')

    y = 62
    for name, val, col, note in items:
        bx = sx(val)
        bw = max(4, bx - x0)
        is_final = "p85" in name
        parts.append(f'  <text x="{x0-8}" y="{y+14}" text-anchor="end" font-size="9.8" font-weight="{700 if is_final else 500}" fill="{NAVY if is_final else NAVY_MID}">{name}</text>')
        parts.append(f'  <rect x="{x0}" y="{y+2}" width="{bw:.1f}" height="18" rx="3" fill="{col}" opacity="{1.0 if is_final else 0.86}"/>')
        if is_final:
            # 95% CI whisker [0.3129, 0.4040]
            ci_l, ci_h = sx(0.3129), sx(0.4040)
            parts.append(f'  <line x1="{ci_l:.1f}" y1="{y+11}" x2="{ci_h:.1f}" y2="{y+11}" stroke="{NAVY}" stroke-width="1.6"/>')
            parts.append(f'  <line x1="{ci_l:.1f}" y1="{y+7}" x2="{ci_l:.1f}" y2="{y+15}" stroke="{NAVY}" stroke-width="1.6"/>')
            parts.append(f'  <line x1="{ci_h:.1f}" y1="{y+7}" x2="{ci_h:.1f}" y2="{y+15}" stroke="{NAVY}" stroke-width="1.6"/>')
            parts.append(f'  <text x="{ci_h+5:.1f}" y="{y+14}" font-size="9.5" font-weight="700" fill="{TEAL}">0.3730</text>')
        else:
            parts.append(f'  <text x="{bx+5:.1f}" y="{y+14}" font-size="9.2" font-weight="600" fill="{col if col==CORAL else NAVY_MID}">{val:.4f}</text>')
            if note:
                parts.append(f'  <text x="{bx+44:.1f}" y="{y+14}" font-size="8.4" fill="{MUTED}">{note}</text>')
        y += 30

    parts.append(f'  <text x="{x0+bar_max/2:.1f}" y="336" text-anchor="middle" font-size="9" fill="{SLATE}">Score_CV（冻结版含 200 次按店 Bootstrap 95% CI [0.3129, 0.4040]）</text>')

    # Divider
    parts.append(f'  <line x1="482" y1="16" x2="482" y2="332" stroke="{BORDER}" stroke-width="1"/>')

    # Right panel: Sensitivity of pure_weight 0.00 / 0.50 / 0.85 / 1.00
    parts.append(f'  <text x="500" y="26" font-size="12" font-weight="700" fill="{NAVY}">(b) 纯冷权重敏感性（0.00 / 0.50 / 0.85 / 1.00）</text>')
    parts.append(f'  <text x="500" y="42" font-size="9.2" fill="{MUTED}">p50 在两主窗冷池反降；p85 在 Score_CV 与 4/4 视图冷池均居首位并支配 p100</text>')

    # Top mini chart: Cold NDCG@100_adj across 3 distinct views (Std=Lag2, B03, B04)
    # Bottom mini chart: Score_CV
    px0, pw = 548, 336
    weights = [0.00, 0.50, 0.85, 1.00]
    w_labels = ["0.00\n(无专家)", "0.50\n(B04折选)", "0.85\n(冻结终版)", "1.00\n(纯专家)"]
    xs = [px0 + 24, px0 + 124, px0 + 234, px0 + 312]

    # Highlight 0.85 vertical band
    parts.append(f'  <rect x="{xs[2]-24}" y="54" width="48" height="248" rx="4" fill="{TEAL_LIGHT}" opacity="0.7"/>')

    # Upper plot: Cold NDCG (y: 66..178, range 0.475..0.585)
    uy0, uy1 = 66, 178
    umin, umax = 0.475, 0.585
    def sy_u(v):
        return uy1 - (v - umin) / (umax - umin) * (uy1 - uy0)

    for gv in [0.48, 0.51, 0.54, 0.57]:
        gy = sy_u(gv)
        parts.append(f'  <line x1="{px0}" y1="{gy:.1f}" x2="{px0+pw}" y2="{gy:.1f}" stroke="#E2E8F0" stroke-width="0.8"/>')
        parts.append(f'  <text x="{px0-6}" y="{gy+3:.1f}" text-anchor="end" font-size="8.5" fill="{MUTED}">{gv:.2f}</text>')
    parts.append(f'  <text x="{px0-38}" y="{(uy0+uy1)/2:.1f}" text-anchor="middle" font-size="8.8" font-weight="600" fill="{SLATE}" transform="rotate(-90 {px0-38} {(uy0+uy1)/2:.1f})">冷池 NDCG_adj</text>')

    series_u = [
        ("Val-B03 冷池", [0.5650, 0.5681, 0.5767, 0.5710], "#7C3AED", 13),
        ("Val-Std/Lag2 冷池", [0.4952, 0.4868, 0.5075, 0.5058], TEAL, -8),
        ("Val-B04 冷池", [0.4933, 0.4956, 0.4971, 0.4950], AMBER, 13),
    ]
    for label, vals, col, dy_lbl in series_u:
        pts = " ".join(f"{xs[i]:.1f},{sy_u(vals[i]):.1f}" for i in range(4))
        parts.append(f'  <polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.1"/>')
        for i, v in enumerate(vals):
            cx, cy = xs[i], sy_u(v)
            r = 4.6 if i == 2 else 3.3
            parts.append(f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{col}" stroke="#FFFFFF" stroke-width="1"/>')
            # Selective crisp value labels avoiding overlap
            if (label.startswith("Val-B03") and i in (0, 2, 3)) or (label.startswith("Val-Std") and i in (1, 2)) or (label.startswith("Val-B04") and i in (2,)):
                off = dy_lbl
                if label.startswith("Val-Std") and i == 1:
                    off = 13
                parts.append(f'  <text x="{cx:.1f}" y="{cy+off:.1f}" text-anchor="middle" font-size="8.4" font-weight="{700 if i==2 else 500}" fill="{col}">{v:.4f}</text>')

    # Legend for upper plot
    lx = 552
    for idx, (label, _, col, _) in enumerate(series_u):
        parts.append(f'  <line x1="{lx}" y1="54" x2="{lx+14}" y2="54" stroke="{col}" stroke-width="2.2"/>')
        parts.append(f'  <text x="{lx+18}" y="57" font-size="8.4" fill="{NAVY_MID}">{label}</text>')
        lx += 110

    # Lower plot: Score_CV (y: 204..294, range 0.360..0.376)
    ly0, ly1 = 204, 294
    lmin, lmax = 0.360, 0.376
    def sy_l(v):
        return ly1 - (v - lmin) / (lmax - lmin) * (ly1 - ly0)

    for gv in [0.360, 0.365, 0.370, 0.375]:
        gy = sy_l(gv)
        parts.append(f'  <line x1="{px0}" y1="{gy:.1f}" x2="{px0+pw}" y2="{gy:.1f}" stroke="#E2E8F0" stroke-width="0.8"/>')
        parts.append(f'  <text x="{px0-6}" y="{gy+3:.1f}" text-anchor="end" font-size="8.5" fill="{MUTED}">{gv:.3f}</text>')
    parts.append(f'  <text x="{px0-38}" y="{(ly0+ly1)/2:.1f}" text-anchor="middle" font-size="8.8" font-weight="600" fill="{BLUE}" transform="rotate(-90 {px0-38} {(ly0+ly1)/2:.1f})">Score_CV</text>')

    sc_vals = [0.3637, 0.3691, 0.3730, 0.3703]
    pts = " ".join(f"{xs[i]:.1f},{sy_l(sc_vals[i]):.1f}" for i in range(4))
    parts.append(f'  <polyline points="{pts}" fill="none" stroke="{BLUE}" stroke-width="2.4"/>')
    for i, v in enumerate(sc_vals):
        cx, cy = xs[i], sy_l(v)
        parts.append(f'  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{4.8 if i==2 else 3.5}" fill="{BLUE}" stroke="#FFFFFF" stroke-width="1"/>')
        parts.append(f'  <text x="{cx:.1f}" y="{cy-8:.1f}" text-anchor="middle" font-size="8.8" font-weight="{700 if i==2 else 600}" fill="{BLUE}">{v:.4f}</text>')

    # X-axis labels
    x_titles = [("0.00", "无专家双基座"), ("0.50", "B04折选"), ("0.85", "冻结终版★"), ("1.00", "纯专家敏感性")]
    for i, (t1, t2) in enumerate(x_titles):
        col = TEAL if i == 2 else NAVY_MID
        parts.append(f'  <text x="{xs[i]:.1f}" y="313" text-anchor="middle" font-size="9.5" font-weight="{700 if i==2 else 600}" fill="{col}">{t1}</text>')
        parts.append(f'  <text x="{xs[i]:.1f}" y="326" text-anchor="middle" font-size="8.2" fill="{TEAL if i==2 else MUTED}">{t2}</text>')

    return _svg_wrap(w, h, "\n".join(parts))


def build_fig3_h1_and_h2_falsification():
    w, h = 920, 340
    parts = [
        f'  <rect x="1" y="1" width="{w-2}" height="{h-2}" rx="8" fill="#FFFFFF" stroke="{BORDER}" stroke-width="1"/>',
    ]

    # Left panel: H1 Decision Increment (x: 16..345)
    parts.append(f'  <text x="22" y="25" font-size="11.8" font-weight="700" fill="{NAVY}">(a) H1 定量证伪：贝叶斯闭式 vs 排序阈值</text>')
    parts.append(f'  <text x="22" y="40" font-size="9" fill="{MUTED}">分品类阈值两主窗均显著落后（95% CI 下端 > 0）</text>')

    lx0, ly0, ly1 = 56, 72, 276
    vmin, vmax = 0.0, 0.26
    def sy1(v):
        return ly1 - (v - vmin) / (vmax - vmin) * (ly1 - ly0)

    for gv in [0.00, 0.05, 0.10, 0.15, 0.20, 0.25]:
        gy = sy1(gv)
        parts.append(f'  <line x1="{lx0}" y1="{gy:.1f}" x2="334" y2="{gy:.1f}" stroke="#E2E8F0" stroke-width="0.8"/>')
        parts.append(f'  <text x="{lx0-6}" y="{gy+3:.1f}" text-anchor="end" font-size="8.5" fill="{MUTED}">{gv:.2f}</text>')

    groups = [
        ("Val-Std", [0.2115, 0.2083, 0.1406], 112),
        ("Val-Lag2", [0.2175, 0.2037, 0.1357], 246),
    ]
    cols = [TEAL, BLUE, CORAL]
    gnames = ["贝叶斯 U≥0", "统一排序阈值", "分品类阈值(证伪)"]
    bw = 30
    for gtitle, vals, gx in groups:
        for i, v in enumerate(vals):
            bx = gx - 48 + i * (bw + 4)
            by = sy1(v)
            bh = ly1 - by
            parts.append(f'  <rect x="{bx}" y="{by:.1f}" width="{bw}" height="{bh:.1f}" rx="3" fill="{cols[i]}" opacity="0.9"/>')
            parts.append(f'  <text x="{bx+bw/2:.1f}" y="{by-5:.1f}" text-anchor="middle" font-size="8.3" font-weight="600" fill="{cols[i]}">{v:.4f}</text>')
        parts.append(f'  <text x="{gx}" y="294" text-anchor="middle" font-size="9.8" font-weight="600" fill="{NAVY}">{gtitle}</text>')

    # Legend left
    for i, (gn, c) in enumerate(zip(gnames, cols)):
        xx = 34 + i * 102
        parts.append(f'  <rect x="{xx}" y="50" width="9" height="9" rx="2" fill="{c}"/>')
        parts.append(f'  <text x="{xx+13}" y="58" font-size="8.4" fill="{NAVY_MID}">{gn}</text>')

    parts.append(f'  <rect x="24" y="304" width="312" height="24" rx="4" fill="{CORAL_LIGHT}" stroke="#FECACA"/>')
    parts.append(f'  <text x="180" y="319" text-anchor="middle" font-size="8.6" fill="#991B1B">贝叶斯 − 分品类 CI：Std [+0.019, +0.124] ｜ Lag2 [+0.028, +0.135]</text>')

    # Divider
    parts.append(f'  <line x1="354" y1="16" x2="354" y2="328" stroke="{BORDER}" stroke-width="1"/>')

    # Right panel: H2 200-sample blind evaluation (x: 368..904)
    parts.append(f'  <text x="372" y="25" font-size="11.8" font-weight="700" fill="{NAVY}">(b) H2 200 样本真实百炼盲测：总成本损失、C/D 误放与 S/A 挽回</text>')
    parts.append(f'  <text x="372" y="40" font-size="9" fill="{MUTED}">先封存 seal.json 后评估；总损失越低越优；δ=0.15 诚实证伪，δ=0.65 (17.5%介入) 点估计最低但按店 CI 跨零</text>')

    rx0, ry0, ry1 = 412, 74, 248
    cmin, cmax = 150, 325
    def sy2(v):
        return ry1 - (v - cmin) / (cmax - cmin) * (ry1 - ry0)

    for gv in [175, 200, 225, 250, 275, 300, 325]:
        gy = sy2(gv)
        parts.append(f'  <line x1="{rx0}" y1="{gy:.1f}" x2="900" y2="{gy:.1f}" stroke="#E2E8F0" stroke-width="0.8"/>')
        parts.append(f'  <text x="{rx0-6}" y="{gy+3:.1f}" text-anchor="end" font-size="8.5" fill="{MUTED}">{gv}</text>')

    h2_bars = [
        ("纯模型 p85", "基线", 298, 221, "C/D:34(D2)", "S/A:84.1%", BLUE),
        ("无护栏 LLM", "全量接管", 306, 209, "C/D:41(D5)↑", "S/A:85.5%", CORAL),
        ("护栏0.15+宏观", "主检验证伪", 301, 224, "C/D:35(D2)", "S/A:84.1%", AMBER),
        ("护栏0.15+LLM", "4.0%介入", 298, 221, "C/D:34(D2)", "S/A:84.1%", SLATE),
        ("护栏0.65+LLM", "17.5%介入★", 276, 196, "C/D:36(D2)", "S/A:88.4%↑", TEAL),
    ]
    step = 96
    for idx, (t1, t2, all_c, pri_c, cd_txt, sa_txt, col) in enumerate(h2_bars):
        cx = rx0 + 48 + idx * step
        # All 200 bar (left) and strict prior 150 bar (right)
        b1x, b2x = cx - 30, cx + 2
        b1y, b2y = sy2(all_c), sy2(pri_c)
        parts.append(f'  <rect x="{b1x}" y="{b1y:.1f}" width="28" height="{ry1-b1y:.1f}" rx="3" fill="{col}"/>')
        parts.append(f'  <text x="{b1x+14}" y="{b1y-4:.1f}" text-anchor="middle" font-size="8.8" font-weight="700" fill="{col}">{all_c}</text>')
        parts.append(f'  <rect x="{b2x}" y="{b2y:.1f}" width="28" height="{ry1-b2y:.1f}" rx="3" fill="{col}" opacity="0.45" stroke="{col}" stroke-width="0.9"/>')
        parts.append(f'  <text x="{b2x+14}" y="{b2y-4:.1f}" text-anchor="middle" font-size="8.4" font-weight="600" fill="{NAVY_MID}">{pri_c}</text>')

        parts.append(f'  <text x="{cx}" y="264" text-anchor="middle" font-size="9.1" font-weight="700" fill="{col if idx in (1,4) else NAVY}">{t1}</text>')
        parts.append(f'  <text x="{cx}" y="277" text-anchor="middle" font-size="8.1" fill="{MUTED}">{t2}</text>')
        parts.append(f'  <text x="{cx}" y="291" text-anchor="middle" font-size="8.0" font-weight="{700 if idx==1 else 500}" fill="{CORAL if idx==1 else SLATE}">{cd_txt}</text>')
        parts.append(f'  <text x="{cx}" y="303" text-anchor="middle" font-size="8.0" font-weight="{700 if idx==4 else 500}" fill="{TEAL if idx==4 else SLATE}">{sa_txt}</text>')

    # Legend right
    parts.append(f'  <rect x="415" y="51" width="10" height="10" rx="2" fill="{NAVY}"/>')
    parts.append(f'  <text x="429" y="60" font-size="8.5" fill="{NAVY_MID}">实心柱：全量 200 样本总损</text>')
    parts.append(f'  <rect x="572" y="51" width="10" height="10" rx="2" fill="{NAVY}" opacity="0.4" stroke="{NAVY}" stroke-width="0.8"/>')
    parts.append(f'  <text x="586" y="60" font-size="8.5" fill="{NAVY_MID}">浅色柱：严格前序 150 样本总损</text>')
    parts.append(f'  <text x="898" y="60" text-anchor="end" font-size="8.3" fill="{CORAL}">注：δ=0.65 按店 95% CI 跨零，不宣称显著</text>')

    parts.append(f'  <rect x="372" y="311" width="528" height="21" rx="4" fill="{TEAL_LIGHT}" stroke="#99F6E4"/>')
    parts.append(f'  <text x="636" y="325" text-anchor="middle" font-size="8.5" fill="{NAVY}">核心结论：粗粒度宏观自动微调证伪 (supports_h2=false)；贝叶斯护栏隔离 D 档失控并聚焦 17.5% 临界区</text>')

    return _svg_wrap(w, h, "\n".join(parts))


def build_fig4_cleanroom_and_roi():
    w, h = 920, 295
    parts = [
        f'  <rect x="1" y="1" width="{w-2}" height="{h-2}" rx="8" fill="#FFFFFF" stroke="{BORDER}" stroke-width="1"/>',
    ]

    # Left panel: Single-core cleanroom budget & memory (x: 16..455)
    parts.append(f'  <text x="22" y="25" font-size="11.6" font-weight="700" fill="{NAVY}">(a) 单核 workers=1 净室耗时（vs 600s）与峰值内存</text>')
    parts.append(f'  <text x="22" y="40" font-size="8.9" fill="{MUTED}">macOS sandbox-exec 断网只读隔离实测；线上 x86 按 2.0x 保守折算仍留 62.6% 余量</text>')

    x0, xmax_w = 148, 286
    def tx(sec):
        return x0 + (sec / 620.0) * xmax_w

    # Limit lines 150s and 600s (drawn behind bars/labels)
    for lv, lbl, col in [(150, "150s内控", TEAL), (600, "600s硬线", CORAL)]:
        lx = tx(lv)
        parts.append(f'  <line x1="{lx:.1f}" y1="54" x2="{lx:.1f}" y2="212" stroke="{col}" stroke-width="1.1" opacity="0.55" stroke-dasharray="3,2"/>')
        parts.append(f'  <text x="{lx:.1f}" y="224" text-anchor="middle" font-size="8.3" font-weight="600" fill="{col}">{lbl}</text>')

    bars_t = [
        ("B05 (seed 997/101)", 83.17, "69.3–83.2s", BLUE),
        ("B06 Public (双跑)", 112.20, "110.5–112.2s", TEAL),
        ("B07 合成泛化夹具", 112.29, "112.3s (3000行)", TEAL),
        ("B06 x86 1.8x 估算", 201.96, "202.0s (余量66.3%)", AMBER),
        ("B06 x86 2.0x 保守", 224.40, "224.4s (余量62.6%)", AMBER),
    ]
    y = 60
    for name, val, txt, col in bars_t:
        bw = tx(val) - x0
        parts.append(f'  <text x="{x0-8}" y="{y+13}" text-anchor="end" font-size="9.2" fill="{NAVY_MID}">{name}</text>')
        parts.append(f'  <rect x="{x0}" y="{y+1}" width="{bw:.1f}" height="17" rx="3" fill="{col}" opacity="0.9"/>')
        parts.append(f'  <text x="{x0+bw+6:.1f}" y="{y+13}" font-size="8.8" font-weight="600" fill="{NAVY}" style="paint-order:stroke;stroke:#FFFFFF;stroke-width:3.5px;stroke-linejoin:round;">{txt}</text>')
        y += 30

    # Memory gauge bar at bottom left
    parts.append(f'  <rect x="22" y="236" width="420" height="44" rx="6" fill="{BG_LIGHT}" stroke="{BORDER}"/>')
    parts.append(f'  <text x="32" y="253" font-size="9.3" font-weight="700" fill="{NAVY}">峰值内存 RSS：384.72 MiB（403,406,848 B） / 2,000 MB 硬限</text>')
    parts.append(f'  <rect x="32" y="261" width="396" height="11" rx="5.5" fill="#E2E8F0"/>')
    parts.append(f'  <rect x="32" y="261" width="{396*0.2017:.1f}" height="11" rx="5.5" fill="{GREEN}"/>')
    parts.append(f'  <text x="122" y="270" font-size="8.3" font-weight="700" fill="{GREEN}">仅占上限 20.17%（余量 79.83%）</text>')

    # Divider
    parts.append(f'  <line x1="462" y1="16" x2="462" y2="282" stroke="{BORDER}" stroke-width="1"/>')

    # Right panel: Copilot live capture + 82.5% / 17.5% Industrial ROI
    parts.append(f'  <text x="478" y="25" font-size="11.6" font-weight="700" fill="{NAVY}">(b) 附M 实采推翻闭环与 82.5% / 17.5% 工业分流 ROI</text>')
    parts.append(f'  <text x="478" y="40" font-size="8.9" fill="{MUTED}">以万级日上新测算：高置信自动直通压降人效成本，临界区聚焦挽回 S/A 潜爆</text>')

    # Stacked bar 1: 82.5% vs 17.5% routing
    parts.append(f'  <text x="478" y="64" font-size="9.6" font-weight="700" fill="{NAVY}">工业审核流量分流（基于 H2 临界边界 |ΔU| = 0.65）</text>')
    bw_tot = 420
    w_auto = bw_tot * 0.825
    w_cop = bw_tot * 0.175
    parts.append(f'  <rect x="478" y="72" width="{w_auto:.1f}" height="32" rx="4" fill="{BLUE}"/>')
    parts.append(f'  <text x="{478+w_auto/2:.1f}" y="92" text-anchor="middle" font-size="10" font-weight="700" fill="#FFFFFF">82.5% 冻结模型直通（免人审 · 免 LLM）</text>')
    parts.append(f'  <rect x="{478+w_auto+3:.1f}" y="72" width="{w_cop-3:.1f}" height="32" rx="4" fill="{TEAL}"/>')
    parts.append(f'  <text x="{478+w_auto+w_cop/2+1.5:.1f}" y="87" text-anchor="middle" font-size="9.2" font-weight="700" fill="#FFFFFF">17.5%</text>')
    parts.append(f'  <text x="{478+w_auto+w_cop/2+1.5:.1f}" y="99" text-anchor="middle" font-size="8" fill="#E6FFFA">Copilot</text>')

    # Stacked bar 2: 28 live cases outcome breakdown
    parts.append(f'  <text x="478" y="128" font-size="9.6" font-weight="700" fill="{NAVY}">附M 28 案在线实采结果分布（10/7 双向推翻闭环达标）</text>')
    w_keep = bw_tot * (18 / 28)
    w_salv = bw_tot * (5 / 28)
    w_intc = bw_tot * (5 / 28)
    parts.append(f'  <rect x="478" y="136" width="{w_keep:.1f}" height="28" rx="4" fill="#64748B"/>')
    parts.append(f'  <text x="{478+w_keep/2:.1f}" y="154" text-anchor="middle" font-size="9.3" font-weight="600" fill="#FFFFFF">维持原判：18 案 (64.3%)</text>')
    parts.append(f'  <rect x="{478+w_keep+2:.1f}" y="136" width="{w_salv-2:.1f}" height="28" rx="4" fill="{GREEN}"/>')
    parts.append(f'  <text x="{478+w_keep+w_salv/2+1:.1f}" y="154" text-anchor="middle" font-size="9" font-weight="700" fill="#FFFFFF">打捞 5 案</text>')
    parts.append(f'  <rect x="{478+w_keep+w_salv+2:.1f}" y="136" width="{w_intc-2:.1f}" height="28" rx="4" fill="{CORAL}"/>')
    parts.append(f'  <text x="{478+w_keep+w_salv+w_intc/2+1:.1f}" y="154" text-anchor="middle" font-size="9" font-weight="700" fill="#FFFFFF">拦截 5 案</text>')

    # 3 KPI cards at bottom right
    cards = [
        ("人工复核工时降幅", "-82.5%", "仅 17.5% 临界款入人工队列", BLUE_LIGHT, BLUE),
        ("单案 LLM 边际成本", "~98 tok", "28案29问仅耗2,831 tok(极低)", TEAL_LIGHT, TEAL),
        ("潜爆挽回 / 误放控制", "88.4% / D=2", "较无护栏 LLM 总损降 9.8%", GREEN_LIGHT, GREEN),
    ]
    cx = 478
    for title, big, sub, bg, col in cards:
        parts.append(f'  <rect x="{cx}" y="180" width="134" height="100" rx="6" fill="{bg}" stroke="{col}" stroke-width="1"/>')
        parts.append(f'  <text x="{cx+67}" y="200" text-anchor="middle" font-size="9" font-weight="700" fill="{NAVY}">{title}</text>')
        parts.append(f'  <text x="{cx+67}" y="234" text-anchor="middle" font-size="16" font-weight="800" fill="{col}">{big}</text>')
        parts.append(f'  <text x="{cx+67}" y="258" text-anchor="middle" font-size="8.1" fill="{NAVY_MID}">{sub}</text>')
        parts.append(f'  <text x="{cx+67}" y="272" text-anchor="middle" font-size="7.7" fill="{MUTED}">实测口径可复验</text>')
        cx += 143

    return _svg_wrap(w, h, "\n".join(parts))


def generate_all(out_dir=OUT_DIR):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    charts = {
        "fig1_architecture.svg": build_fig1_architecture(),
        "fig2_ablation_and_sensitivity.svg": build_fig2_ablation_and_sensitivity(),
        "fig3_h1_and_h2_falsification.svg": build_fig3_h1_and_h2_falsification(),
        "fig4_cleanroom_and_roi.svg": build_fig4_cleanroom_and_roi(),
    }
    paths = {}
    for name, svg in charts.items():
        p = out_dir / name
        p.write_text(svg, encoding="utf-8")
        paths[name] = p
    return paths


if __name__ == "__main__":
    generated = generate_all()
    for name, path in generated.items():
        print(f"Generated {path} ({path.stat().st_size} bytes)")
