#!/usr/bin/env python3
"""48kHz Bailian qwen_sunny_pod (monkey_rich_06) narration synthesizer & timing aligner.

- Uses /Users/monkey/Projects/shared-tts/bailian_tts.py (qwen-audio-3.1-tts-plus / qwen_sunny_pod).
- Never logs, prints, or stores any API key.
- Outputs all intermediate audio & timing manifests strictly under data/logs/m4_video_build/.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

SHARED_TTS_DIR = Path("/Users/monkey/Projects/shared-tts")
if str(SHARED_TTS_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_TTS_DIR))

import bailian_tts  # type: ignore  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "data" / "logs" / "m4_video_build"
AUDIO_DIR = BUILD_DIR / "audio"
RAW_DIR = AUDIO_DIR / "raw_1x"
TRIM_DIR = AUDIO_DIR / "trimmed_1x"
PROC_DIR = AUDIO_DIR / "proc_speed"

SAMPLE_RATE = 48000
VOICE_ALIAS = "qwen_sunny_pod"
MODEL_ID = "qwen-audio-3.1-tts-plus"
PRESET_NAME = "monkey_rich_06"

# 14 scenes across 5 acts. Each scene has:
# - tts_text: natural spoken phrasing for qwen-audio-3.1-tts-plus (zero [gasp], zero <break>)
# - cues: list of crisp 1-line Chinese subtitle strings matching tts_text in exact order
SCENES: List[Dict[str, Any]] = [
    {
        "id": "S01",
        "act": 1,
        "act_name": "01 · 业务痛点与非对称账本",
        "title": "SHEIN AI 创新挑战赛 · O1 爆品早知道",
        "tts_text": (
            "大家好，我是队伍 Monkey，一人全栈参加 SHEIN AI 创新挑战赛 O一 爆品早知道。"
            "面对跨境快时尚新品上架首日零销量反馈难题，我们交付了冻结离线主模型与贝叶斯护栏 Copilot 协同方案。"
        ),
        "cues": [
            "大家好，我是队伍 Monkey，一人全栈参加 SHEIN O1 爆品早知道",
            "针对跨境快时尚新品上架首日零销量反馈的业务难题",
            "我们打造了冻结离线主模型与贝叶斯护栏 Copilot 协同方案",
        ],
    },
    {
        "id": "S02",
        "act": 1,
        "act_name": "01 · 业务痛点与非对称账本",
        "title": "不对称代价账本、冷启动新店与滞后漂移",
        "tts_text": (
            "首日选品面临不对称账本：错拒 S 或 A 档潜爆品损失负十二与负八，"
            "误放 C 或 D 档滞销品损失负三与负四。"
            "近三成新品来自无历史新店，店铺月表存在滞后与 B07 漂移，线上更限定单核六百秒与两 GB 离线红线。"
        ),
        "cues": [
            "首日选品面临高度不对称账本：错拒 S/A 潜爆损 -12 / -8",
            "而误放 C/D 滞销品损失为 -3 / -4，呈 4 倍代价不对称",
            "近三成新品来自无历史新店，月表还存在滞后与 B07 漂移挑战",
            "线上更限定单核 600s、峰值内存 2 GB 的离线硬门禁",
        ],
    },
    {
        "id": "S03",
        "act": 1,
        "act_name": "01 · 业务痛点与非对称账本",
        "title": "贝叶斯最小期望损失闭式边界 U(x) ≥ 0",
        "tts_text": (
            "我们放弃经验调阈值，直接推导贝叶斯最小期望损失闭式边界："
            "十二倍 S 档加八倍 A 档概率，减去三倍 C 档与四倍 D 档概率，"
            "效用边际 U x 大于等于零即放行，零超参天然适配全托管、半托管与自运营三类模式。"
        ),
        "cues": [
            "我们放弃经验调阈值，直接基于代价矩阵推导贝叶斯闭式边界",
            "ΔU(x) = 12·p_S + 8·p_A - 3·p_C - 4·p_D ≥ 0 即放行",
            "零阈值超参，天然适配全托管、半托管与自运营三类模式",
        ],
    },
    {
        "id": "S04",
        "act": 2,
        "act_name": "02 · light-pair-p85 架构与单核 110s 实录",
        "title": "77 维双基座 + 59 列 Shop-Masked 四象限路由",
        "tts_text": (
            "主模型 light pair p85 严守前序无泄漏契约，构建 F1 到 F5 共 77 维特征，"
            "训练按店五折 LightGBM 与 XGBoost 双基座前序定权融合。"
            "叠加 59 列 Shop Masked 轻量冷启动专家，彻底屏蔽月表与商家编码，"
            "按四象限固定路由，纯冷锁定 0.85，仅混排序分不扰动概率决策。"
        ),
        "cues": [
            "冻结主模型 light-pair-p85 严守前序无泄漏，构建 77 维 F1–F5 特征",
            "训练按店 5 折 LightGBM + XGBoost 双基座，按前序对数损失定权融合",
            "叠加 59 列 Shop-Masked 冷启动专家，彻底屏蔽 F2 月表与商家编码",
            "四象限固定路由，纯冷锁定 0.85，仅混合排序分、不扰动概率决策",
        ],
    },
    {
        "id": "S05",
        "act": 2,
        "act_name": "02 · light-pair-p85 架构与单核 110s 实录",
        "title": "官方四视图全量成绩与 Val-Lag2 抗滞后实证",
        "tts_text": (
            "四视图实测，主窗加权 Score CV 达 0.37297404，"
            "显著优于官方基线 0.284 与 M1 保底，按店聚类 95% 置信区间下端严格大于零。"
            "月表滞后视图 Val Lag2 反升至 0.3736，全部四视图冷启动均优于双基座，单窗区间跨零已如实披露。"
        ),
        "cues": [
            "四视图实测，主窗加权 Score_CV 达 0.37297404",
            "显著优于官方基线 0.284 与 M1 保底，按店 95% CI 下端严格大于 0",
            "月表滞后视图 Val-Lag2 反升至 0.3736，抗滞后鲁棒性强",
            "全部 4/4 视图冷启动均优于双基座，单窗配对 CI 跨零已如实披露",
        ],
    },
    {
        "id": "S06",
        "act": 2,
        "act_name": "02 · light-pair-p85 架构与单核 110s 实录",
        "title": "单核 workers=1 净室 110s 实录与公开榜放行",
        "tts_text": (
            "终评包仅 17 个文件、20.6 KB。单核 workers 等于 1 断网净室实测，"
            "B06 公开榜耗时 112.20 秒与 110.50 秒，峰值内存 384.72 MB，折算 x86 远低于 600 秒。"
            "异种子 101 与 997 哈希逐字节一致，公开榜放行率 59.1667%，剔除全托管尾部并打捞自运营潜爆。"
        ),
        "cues": [
            "终评包仅 17 文件 20.6 KB，单核 workers=1 断网净室串行实测",
            "B06 耗时 112.20s / 110.50s，峰值 RSS 384.72 MiB，远低于 600s 红线",
            "异种子 101 / 997 SHA-256 逐字节一致，三项防泄漏扰动全通过",
            "公开榜放行率 59.1667%，精准剔除全托管尾部并打捞自运营潜爆",
        ],
    },
    {
        "id": "S07",
        "act": 3,
        "act_name": "03 · 附M Copilot 实时闭环走读",
        "title": "零密钥断网 0.568s 闭环与开放 API 安全设置",
        "tts_text": (
            "附 M Copilot 与主包物理隔离，纯标准库零构建，断网零密钥实测 0.568 秒跑通全闭环。"
            "开放双协议 API 设置严守零预填、密码遮罩与零浏览器存储，"
            "仅监听本机回环并只外发四个枚举标签，鉴权异常秒退确定性模式。"
        ),
        "cues": [
            "附M Copilot 与主包物理隔离，纯标准库零构建，断网 0.568s 全闭环",
            "开放双协议 API 设置：严守零预填、密码遮罩与零浏览器存储",
            "仅监听 127.0.0.1 回环，在线追问只外发 4 个脱敏枚举标签",
            "401 鉴权或超时异常自动回退本地确定性模式，零密钥回显",
        ],
    },
    {
        "id": "S08",
        "act": 3,
        "act_name": "03 · 附M Copilot 实时闭环走读",
        "title": "28 案高冲突优先队列与真实脱敏 Web UI",
        "tts_text": (
            "画面展示真实脱敏 Web 界面。系统仅凭审前可见信号筛出 28 案高冲突优先队列，顶部实时追踪双进度。"
            "单案呈现分箱画像、五档概率、字段遮蔽反事实与原生归因，直连中国政府网统计公报，强制先验 robots 与五秒超时失败关闭。"
        ),
        "cues": [
            "画面展示真实脱敏 Web UI：仅凭审前信号筛出 28 案高冲突优先队列",
            "顶部实时展示双进度计数器，严格隔离在线实采与离线回放",
            "单案并列呈现分箱画像、五档概率、遮蔽反事实与原生 pred_contrib 归因",
            "直连中国政府网公开统计公报，强制先验 robots.txt 与 5 秒超时失败关闭",
        ],
    },
    {
        "id": "S09",
        "act": 3,
        "act_name": "03 · 附M Copilot 实时闭环走读",
        "title": "28/25 在线实采、10/7 双向推翻与诚实口径",
        "tts_text": (
            "固化哈希链已通过 CLI 验签，达成 28 案在线交互超额完成 25 案目标，"
            "并实现 10 案双向推翻超额完成 7 案目标，含五例打捞与五例拦截，29 次百炼千问 Plus 调用仅耗 2831 tokens。"
            "诚实说明：首案 CASE 007 由选手本人完成，其余 27 案经授权由浏览器代理全盲态实时交互并复核。"
        ),
        "cues": [
            "固化哈希链通过 CLI 验签：达成 28/25 在线交互与 10/7 双向推翻",
            "含 5 例正向打捞与 5 例反向拦截，29 次 qwen-plus 实调仅耗 2,831 tokens",
            "诚实口径：首案 CASE-007 由选手本人于 Web UI 完成",
            "第 2–28 案经选手授权由浏览器代理全盲态实时多轮交互并复核",
        ],
    },
    {
        "id": "S10",
        "act": 3,
        "act_name": "03 · 附M Copilot 实时闭环走读",
        "title": "三案脱敏走读：CASE-007 / CASE-020 / CASE-024",
        "tts_text": (
            "看三案脱敏走读：全托管运动玩具 CASE 007 原始边际负 0.391，"
            "双追问剔除店铺拖累叠加宏观增幅 15.7% 翻正打捞；"
            "半托管 CASE 020 剔除店铺先验后边际收敛，复核定价打捞；"
            "自运营 CASE 024 模型看涨正 2.12 却缺失图文素材，果断反向拦截。"
        ),
        "cues": [
            "CASE-007（运动玩具·全托管）：原始 ΔU=-0.391，双追问剔除店铺拖累",
            "叠加体育娱乐宏观 +15.7% 翻正至 +0.132，正向打捞放行（R02）",
            "CASE-020（半托管服饰）：遮蔽店铺先验后边际收敛，复核定价打捞（R06）",
            "CASE-024（自运营服饰）：模型看涨 +2.12 但图文素材缺失，反向拦截（R01）",
        ],
    },
    {
        "id": "S11",
        "act": 4,
        "act_name": "04 · H1/H2 消融证伪与工业 ROI",
        "title": "负向消融果断裁撤、p85 冻结与 H1 贝叶斯最优",
        "tts_text": (
            "研发坚持不堆砌、敢证伪。分组 LambdaRank、主营尺度对齐、重专家加单批校准"
            "全部掉分或超时，果断裁撤；冷权重 p50 主窗退化，拍板冻结四视图全正的 p85。"
            "H一 对照亦证实分品类阈值显著落后于贝叶斯闭式解。"
        ),
        "cues": [
            "研发坚持不堆砌、敢证伪：三项负增益或超时扩展果断裁撤",
            "LambdaRank、主营尺度对齐、重专家+单批校准均掉分或耗时 281.5s 超限",
            "冷权重 p50 主窗冷池退化，拍板冻结 4/4 视图全正的 p85",
            "H1 亦证实：分品类排序阈值在两主窗均显著落后于贝叶斯闭式解",
        ],
    },
    {
        "id": "S12",
        "act": 4,
        "act_name": "04 · H1/H2 消融证伪与工业 ROI",
        "title": "H2 200 样本真实 qwen-plus 先封存后盲测",
        "tts_text": (
            "H二 严格先封存、再盲测、后评估，完成 200 条真实千问 Plus 脱敏盲测。"
            "协议主检验 delta 等于 0.15 宏观自动翻牌诚实证伪，supports h2 为 false；"
            "无护栏大模型全量接管总损恶化至 306，高于纯模型 298 且 D 档误放翻倍；"
            "而 delta 等于 0.65 护栏压至最低 276，前序降至 196，按店区间跨零不宣称统计显著。"
        ),
        "cues": [
            "H2 严格先封存 seal.json，完成 200 条真实 qwen-plus 脱敏盲测",
            "协议主检验 δ=0.15 宏观自动翻牌诚实证伪（supports_h2 = false）",
            "无护栏 LLM 全量接管总损恶化至 306（vs 纯模型 298），D 档误放翻倍",
            "δ=0.65 护栏压至最低总损 276（前序 196），按店 CI 跨零不宣称显著",
        ],
    },
    {
        "id": "S13",
        "act": 4,
        "act_name": "04 · H1/H2 消融证伪与工业 ROI",
        "title": "82.5% 机审直通 + 17.5% 临界区 Copilot 工业 ROI",
        "tts_text": (
            "由此确立工业落地范式：82.5% 高置信新品由冻结主模型直通，"
            "仅 17.5% 临界冲突样本交由 Copilot 买手工作台。"
            "按日均万品测算，较全人工省八成以上工时，较无护栏大模型省八成以上算力并稳守 D 档底线。"
        ),
        "cues": [
            "确立工业落地范式：82.5% 高置信样本由冻结主模型全自动直通",
            "仅 17.5% 临界冲突样本（|ΔU| < 0.65）进入 Copilot 买手工作台",
            "按日均万品测算，较全人工节省 82.5% 审核工时",
            "较无护栏 LLM 节省 82.5% Token 算力并稳守 D 档风控底线",
        ],
    },
    {
        "id": "S14",
        "act": 5,
        "act_name": "05 · 5 分钟复现与合规声明",
        "title": "一键零密钥复现 · 团队与 P0-4/P0-5 合规收口",
        "tts_text": (
            "成果支持五分钟零密钥一键复现：运行 predict.py 110 秒还原主模型预测，"
            "执行 copilot CLI 验签、自检与本地工作台一分钟完整核验。"
            "队伍 Monkey 一人全栈交付，恪守 P0 4 与 P0 5 底线："
            "零官方原表、零权重、零密钥、零隐私入库，净室审计全绿。感谢各位评委审阅！"
        ),
        "cues": [
            "5 分钟零密钥一键复现：predict.py 110s 离线还原公开榜预测",
            "copilot CLI 验签、自检与本地工作台 1 分钟内完整核验",
            "队伍 Monkey 一人全栈交付，恪守 P0-4 / P0-5 合规底线",
            "零原表、零权重、零密钥、零个人隐私入库，净室审计全绿，感谢审阅！",
        ],
    },
]


def read_wav_mono_f32(path: Path) -> Tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        assert sw == 2, f"Expected 16-bit PCM, got {sw * 8}-bit"
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1)
    return arr, sr


def write_wav_mono_s16(path: Path, samples: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def trim_and_tighten_audio(
    in_wav: Path,
    out_wav: Path,
    *,
    db_thresh: float = -43.0,
    head_pad_s: float = 0.030,
    tail_pad_s: float = 0.065,
    max_internal_gap_s: float = 0.25,
    target_internal_gap_s: float = 0.16,
) -> Dict[str, float]:
    """Gently trim outer silence (preserving onset & tail decay) and tighten overly long internal pauses."""
    y, sr = read_wav_mono_f32(in_wav)
    orig_dur = len(y) / sr
    frame_len = int(sr * 0.010)  # 10ms
    n_frames = len(y) // frame_len
    if n_frames == 0:
        write_wav_mono_s16(out_wav, y, sr)
        return {"orig_dur": orig_dur, "new_dur": orig_dur}

    frames = y[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms)
    active = rms_db > db_thresh

    idx = np.where(active)[0]
    if len(idx) == 0:
        write_wav_mono_s16(out_wav, y, sr)
        return {"orig_dur": orig_dur, "new_dur": orig_dur}

    start_f = max(0, int(idx[0]) - int(head_pad_s / 0.010))
    end_f = min(n_frames, int(idx[-1]) + 1 + int(tail_pad_s / 0.010))
    y_trimmed = y[start_f * frame_len : min(len(y), end_f * frame_len)]

    # Tightening long internal pauses (> max_internal_gap_s -> target_internal_gap_s) with 12ms crossfade
    sub_n = len(y_trimmed) // frame_len
    sub_frames = y_trimmed[: sub_n * frame_len].reshape(sub_n, frame_len)
    sub_rms = np.sqrt(np.mean(sub_frames * sub_frames, axis=1) + 1e-12)
    sub_silent = (20.0 * np.log10(sub_rms)) <= db_thresh

    max_gap_f = int(round(max_internal_gap_s / 0.010))
    keep_gap_f = int(round(target_internal_gap_s / 0.010))

    chunks: List[np.ndarray] = []
    i = 0
    cursor = 0
    while i < sub_n:
        if sub_silent[i]:
            j = i
            while j < sub_n and sub_silent[j]:
                j += 1
            gap_len = j - i
            if i > 0 and j < sub_n and gap_len > max_gap_f:
                # Keep left half of target gap + right half of target gap with smooth crossfade
                left_keep = keep_gap_f // 2
                right_keep = keep_gap_f - left_keep
                cut_start = (i + left_keep) * frame_len
                cut_end = (j - right_keep) * frame_len
                chunks.append(y_trimmed[cursor:cut_start])
                cursor = cut_end
            i = j
        else:
            i += 1
    chunks.append(y_trimmed[cursor:])

    if len(chunks) == 1:
        y_out = chunks[0]
    else:
        xfade = int(sr * 0.012)
        out = chunks[0]
        for nxt in chunks[1:]:
            if len(out) > xfade and len(nxt) > xfade:
                w_out = np.linspace(1.0, 0.0, xfade, dtype=np.float32)
                w_in = np.linspace(0.0, 1.0, xfade, dtype=np.float32)
                mixed = out[-xfade:] * w_out + nxt[:xfade] * w_in
                out = np.concatenate([out[:-xfade], mixed, nxt[xfade:]])
            else:
                out = np.concatenate([out, nxt])
        y_out = out

    # Add gentle 10ms fade-in and 25ms fade-out so boundaries have zero DC clicks & natural decay
    fi = min(int(sr * 0.010), len(y_out) // 4)
    fo = min(int(sr * 0.025), len(y_out) // 4)
    if fi > 0:
        y_out = y_out.copy()
        y_out[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
    if fo > 0:
        y_out[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)

    write_wav_mono_s16(out_wav, y_out, sr)
    return {"orig_dur": round(orig_dur, 3), "new_dur": round(len(y_out) / sr, 3)}


def find_cue_boundaries(wav_path: Path, cues: List[str]) -> List[Tuple[float, float]]:
    """Split a scene clip into subtitle cue intervals aligned to real acoustic silence valleys."""
    y, sr = read_wav_mono_f32(wav_path)
    dur = len(y) / sr
    if len(cues) <= 1:
        return [(0.0, dur)]

    # Expected cumulative ratios by spoken weight (CJK=1.0, alnum token=0.65)
    def weight(text: str) -> float:
        cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
        non = len(re.findall(r"[A-Za-z0-9.+-]+", text))
        return max(1.0, cjk + 1.4 * non)

    weights = [weight(c) for c in cues]
    total_w = sum(weights)
    target_fracs = []
    acc = 0.0
    for w in weights[:-1]:
        acc += w
        target_fracs.append(acc / total_w)

    frame_len = int(sr * 0.010)
    n_frames = len(y) // frame_len
    frames = y[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    # Smooth over 50ms window to find genuine inter-clause valleys
    kernel = np.ones(5, dtype=np.float32) / 5.0
    smooth_rms = np.convolve(rms, kernel, mode="same")

    cuts: List[float] = [0.0]
    prev_t = 0.0
    for idx_f, frac in enumerate(target_fracs):
        exp_t = frac * dur
        # Search within ±1.35s around proportional estimate, staying ordered
        lo = max(prev_t + 1.2, exp_t - 1.35)
        hi = min(dur - 1.0, exp_t + 1.35)
        if hi <= lo:
            best_t = exp_t
        else:
            lo_f = max(0, int(lo * 100))
            hi_f = min(n_frames - 1, int(hi * 100))
            window = smooth_rms[lo_f : hi_f + 1]
            # Slight distance penalty so we pick a clear valley closest to expected time
            dists = np.abs((np.arange(lo_f, hi_f + 1) / 100.0) - exp_t)
            score = window + 0.004 * dists
            best_f = lo_f + int(np.argmin(score))
            best_t = best_f / 100.0
        cuts.append(best_t)
        prev_t = best_t
    cuts.append(dur)
    return [(round(cuts[k], 3), round(cuts[k + 1], 3)) for k in range(len(cues))]


def synthesize_raw_scenes(force: bool = False) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    voice_id = bailian_tts.resolve_voice_alias(VOICE_ALIAS)
    client = None
    for sc in SCENES:
        out_raw = RAW_DIR / f"{sc['id']}.wav"
        if out_raw.exists() and not force:
            continue
        if client is None:
            client = bailian_tts.build_client(region="cn-beijing", timeout=90.0)
        print(f"[TTS] Synthesizing {sc['id']} ({len(sc['tts_text'])} chars)...", flush=True)
        audio_bytes, _, _ = bailian_tts.synthesize_segment_ws(
            client=client,
            text=sc["tts_text"],
            model=MODEL_ID,
            voice=voice_id,
            sample_rate=SAMPLE_RATE,
            rate=1.08,
            enable_ssml=False,
            word_timestamp_enabled=False,
        )
        out_raw.write_bytes(audio_bytes)
        y_chk, sr_chk = read_wav_mono_f32(out_raw)
        print(f"      -> {out_raw.name} ({len(y_chk) / sr_chk:.2f}s)", flush=True)


def build_master_audio(
    *,
    speed: float | None = None,
    scene_gap_s: float = 0.18,
    intro_pad_s: float = 0.40,
    outro_pad_s: float = 0.65,
    force_synth: bool = False,
    run_whisper_qa: bool = True,
) -> Dict[str, Any]:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    TRIM_DIR.mkdir(parents=True, exist_ok=True)
    PROC_DIR.mkdir(parents=True, exist_ok=True)

    synthesize_raw_scenes(force=force_synth)

    # Step 1: Trim silence on 1.0x clean clips
    trim_stats = {}
    total_trim_1x = 0.0
    for sc in SCENES:
        raw_p = RAW_DIR / f"{sc['id']}.wav"
        trim_p = TRIM_DIR / f"{sc['id']}.wav"
        st = trim_and_tighten_audio(raw_p, trim_p)
        trim_stats[sc["id"]] = st
        total_trim_1x += st["new_dur"]

    # Choose natural speed so total duration hits 266-280s (within 260-285s hard target!)
    gaps_total = intro_pad_s + outro_pad_s + scene_gap_s * (len(SCENES) - 1)
    if speed is None:
        if total_trim_1x / 1.10 + gaps_total >= 262.0 and total_trim_1x / 1.10 + gaps_total <= 283.0:
            chosen_speed = 1.10
        elif total_trim_1x / 1.08 + gaps_total >= 262.0 and total_trim_1x / 1.08 + gaps_total <= 283.0:
            chosen_speed = 1.08
        else:
            target_speech = 276.0 - gaps_total
            chosen_speed = max(1.02, min(1.12, round(total_trim_1x / target_speech, 3)))
    else:
        chosen_speed = speed

    print(
        f"[AUDIO] 1.0x trimmed speech={total_trim_1x:.2f}s, gaps={gaps_total:.2f}s "
        f"-> chosen_speed={chosen_speed:.3f}x (est total={total_trim_1x / chosen_speed + gaps_total:.2f}s)",
        flush=True,
    )

    # Step 2: Apply monkey_rich_06 pitch+speed single pass per scene
    scene_timeline: List[Dict[str, Any]] = []
    all_cues: List[Dict[str, Any]] = []
    assembled_chunks: List[np.ndarray] = [np.zeros(int(SAMPLE_RATE * intro_pad_s), dtype=np.float32)]
    cursor_s = intro_pad_s

    for idx, sc in enumerate(SCENES):
        trim_p = TRIM_DIR / f"{sc['id']}.wav"
        proc_p = PROC_DIR / f"{sc['id']}.wav"
        bailian_tts.apply_timbre_preset(
            trim_p,
            proc_p,
            preset_name=PRESET_NAME,
            apply_speed=True,
            apply_eq=False,
            speed_override=chosen_speed,
            sample_rate=SAMPLE_RATE,
        )
        y, sr = read_wav_mono_f32(proc_p)
        dur = len(y) / sr
        start_s = cursor_s
        end_s = cursor_s + dur

        rel_cues = find_cue_boundaries(proc_p, sc["cues"])
        scene_cues = []
        for c_idx, ((c_start, c_end), c_text) in enumerate(zip(rel_cues, sc["cues"])):
            cue_obj = {
                "scene_id": sc["id"],
                "cue_index": len(all_cues) + 1,
                "start": round(start_s + c_start, 3),
                "end": round(start_s + c_end, 3),
                "text": c_text,
            }
            all_cues.append(cue_obj)
            scene_cues.append(cue_obj)

        scene_timeline.append(
            {
                "id": sc["id"],
                "act": sc["act"],
                "act_name": sc["act_name"],
                "title": sc["title"],
                "start": round(start_s, 3),
                "end": round(end_s, 3),
                "duration": round(dur, 3),
                "display_start": round(0.0 if idx == 0 else start_s - scene_gap_s / 2.0, 3),
                "display_end": round(end_s + (outro_pad_s if idx == len(SCENES) - 1 else scene_gap_s / 2.0), 3),
                "cues": scene_cues,
            }
        )
        assembled_chunks.append(y)
        cursor_s = end_s
        if idx < len(SCENES) - 1:
            assembled_chunks.append(np.zeros(int(SAMPLE_RATE * scene_gap_s), dtype=np.float32))
            cursor_s += scene_gap_s

    assembled_chunks.append(np.zeros(int(SAMPLE_RATE * outro_pad_s), dtype=np.float32))
    cursor_s += outro_pad_s

    voice_raw = AUDIO_DIR / "voice_assembled_raw.wav"
    voice_eq = AUDIO_DIR / "voice_eq.wav"
    voice_master = AUDIO_DIR / "narration_master_48k.wav"

    full_audio = np.concatenate(assembled_chunks)
    write_wav_mono_s16(voice_raw, full_audio, SAMPLE_RATE)

    # Step 3: Apply monkey_rich_06 podcast warm EQ to assembled voice track
    eq_meta = bailian_tts.apply_timbre_preset(
        voice_raw,
        voice_eq,
        preset_name=PRESET_NAME,
        apply_speed=False,
        apply_eq=True,
        sample_rate=SAMPLE_RATE,
    )

    # Step 4: Gentle -14.0 LUFS / TP <= -1.5 dBTP normalization at 48kHz
    norm_meta = bailian_tts.normalize_gentle_preserve_tail(
        voice_eq,
        voice_master,
        sample_rate=SAMPLE_RATE,
        target_lufs=-14.0,
        target_tp=-1.5,
    )

    probe = bailian_tts.ffprobe_audio(voice_master)
    loud = bailian_tts.measure_loudness(voice_master)
    tail = bailian_tts.check_tail_decay(voice_master)

    # Write SRT file
    srt_path = BUILD_DIR / "subtitles.srt"
    srt_lines = []
    for cue in all_cues:
        def fmt_ts(sec: float) -> str:
            ms = int(round(sec * 1000))
            h, rem = divmod(ms, 3600000)
            m, rem = divmod(rem, 60000)
            s, ms_part = divmod(rem, 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms_part:03d}"

        srt_lines.append(f"{cue['cue_index']}\n{fmt_ts(cue['start'])} --> {fmt_ts(cue['end'])}\n{cue['text']}\n")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    # Optional local Whisper QA check (per-scene so long audio never skips middle chunks)
    whisper_qa = None
    if run_whisper_qa:
        try:
            parts = []
            for sc in SCENES:
                seg_txt = bailian_tts.run_whisper_cli(PROC_DIR / f"{sc['id']}.wav")
                parts.append(f"[{sc['id']}] {seg_txt}")
            transcript = "\n".join(parts)
            required = [
                "Monkey", "0.37", "112", "110", "384", "59",
                "0.568", "28", "10", "007", "020", "024",
                "306", "276", "196", "82.5", "17.5",
            ]
            qa_res = bailian_tts.check_transcript(transcript, required_terms=required)
            whisper_qa = {
                "passed": qa_res["passed"],
                "missing": qa_res["missing_terms"],
                "leaked_tags": qa_res["leaked_tags"],
                "transcript_len": len(transcript),
                "transcript_preview": transcript[:600],
            }
            (BUILD_DIR / "whisper_transcript.txt").write_text(transcript, encoding="utf-8")
        except Exception as exc:
            whisper_qa = {"error": str(exc)}

    manifest = {
        "model": MODEL_ID,
        "voice_alias": VOICE_ALIAS,
        "preset": PRESET_NAME,
        "chosen_speed": chosen_speed,
        "scene_gap_s": scene_gap_s,
        "intro_pad_s": intro_pad_s,
        "outro_pad_s": outro_pad_s,
        "total_duration_s": round(float(probe.get("duration_s", cursor_s)), 3),
        "sample_rate": probe.get("sample_rate"),
        "channels": probe.get("channels"),
        "loudness": {
            "integrated_lufs": round(loud["input_i"], 2),
            "true_peak_dbtp": round(loud["input_tp"], 2),
            "lra": round(loud["input_lra"], 2),
        },
        "normalization": norm_meta,
        "eq": eq_meta,
        "tail_check": tail,
        "whisper_qa": whisper_qa,
        "master_wav": str(voice_master),
        "srt_path": str(srt_path),
        "scenes": scene_timeline,
        "cues": all_cues,
    }
    manifest_path = BUILD_DIR / "audio_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[AUDIO DONE] duration={manifest['total_duration_s']:.2f}s, "
        f"sr={manifest['sample_rate']}Hz, LUFS={manifest['loudness']['integrated_lufs']}, "
        f"TP={manifest['loudness']['true_peak_dbtp']} dBTP",
        flush=True,
    )
    if whisper_qa:
        print(f"[WHISPER QA] passed={whisper_qa.get('passed')} missing={whisper_qa.get('missing')}", flush=True)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthesize 48kHz narration for O1 demo video")
    parser.add_argument("--speed", type=float, default=None, help="Override speed multiplier (e.g. 1.06 or 1.10)")
    parser.add_argument("--scene-gap", type=float, default=0.18, help="Gap between scenes in seconds")
    parser.add_argument("--force-synth", action="store_true", help="Re-synthesize raw TTS clips even if cached")
    parser.add_argument("--no-whisper", action="store_true", help="Skip local Whisper QA")
    args = parser.parse_args()
    build_master_audio(
        speed=args.speed,
        scene_gap_s=args.scene_gap,
        force_synth=args.force_synth,
        run_whisper_qa=not args.no_whisper,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
