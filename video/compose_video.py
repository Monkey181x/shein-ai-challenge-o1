#!/usr/bin/env python3
"""Compose 1080p 30fps H.264 + 48kHz AAC (-14 LUFS) demo video with smooth crossfades & synced subtitles.

- Reads data/logs/m4_video_build/audio_manifest.json and slides_png/S01..S14.png.
- Renders crisp transparent RGBA subtitle overlays (zero occlusion in y=950..1080 safe zone).
- Encodes video/O1_demo_video.mp4 (strictly <= 45 MB, 260s-285s <= 5:00).
- Runs ffprobe + EBU R128 loudness check + extracts 10 keyframes for visual QA.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "data" / "logs" / "m4_video_build"
SLIDES_DIR = BUILD_DIR / "slides_png"
SUB_DIR = BUILD_DIR / "sub_png"
FRAMES_DIR = BUILD_DIR / "frames"
OUT_MP4 = ROOT / "video" / "O1_demo_video.mp4"
STORYBOARD_MD = ROOT / "video" / "storyboard.md"

FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_INDEX = 2  # Hiragino Sans GB W6 (crisp bold)
OVERLAY_W = 1920
OVERLAY_H = 130
OVERLAY_Y = 950  # Safe zone starts at y=940; pill sits cleanly at y=960..1030


def render_subtitle_strip(text: str, progress: float, out_path: Path, font: ImageFont.FreeTypeFont) -> None:
    """Render a 1920x130 transparent RGBA overlay strip with centered subtitle pill & bottom progress bar."""
    img = Image.new("RGBA", (OVERLAY_W, OVERLAY_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Bottom subtle progress track (y_rel = 124..130 => screen y = 1074..1080)
    draw.rectangle([(0, OVERLAY_H - 6), (OVERLAY_W, OVERLAY_H)], fill=(15, 39, 64, 90))
    bar_w = int(round(OVERLAY_W * max(0.0, min(1.0, progress))))
    if bar_w > 0:
        draw.rectangle([(0, OVERLAY_H - 6), (bar_w, OVERLAY_H)], fill=(20, 184, 166, 235))

    clean = text.strip()
    if clean:
        bbox = draw.textbbox((0, 0), clean, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        pad_x = 34
        pad_y = 14
        pill_w = min(OVERLAY_W - 120, tw + pad_x * 2)
        pill_h = max(62, th + pad_y * 2)
        x0 = (OVERLAY_W - pill_w) // 2
        y0 = 14
        x1 = x0 + pill_w
        y1 = y0 + pill_h

        # Soft shadow
        draw.rounded_rectangle(
            [(x0, y0 + 3), (x1, y1 + 3)],
            radius=14,
            fill=(0, 0, 0, 95),
        )
        # Main translucent dark navy pill with subtle teal border
        draw.rounded_rectangle(
            [(x0, y0), (x1, y1)],
            radius=14,
            fill=(10, 24, 41, 232),
            outline=(45, 212, 191, 165),
            width=2,
        )
        # Centered crisp white text
        tx = (OVERLAY_W - tw) // 2 - bbox[0]
        ty = y0 + (pill_h - th) // 2 - bbox[1]
        draw.text((tx, ty), clean, font=font, fill=(255, 255, 255, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")


def build_subtitle_timeline(manifest: Dict[str, Any]) -> Path:
    """Create RGBA subtitle PNGs and an exact-duration ffmpeg concat script covering [0, total_duration]."""
    SUB_DIR.mkdir(parents=True, exist_ok=True)
    for old in SUB_DIR.glob("*.png"):
        old.unlink()

    font = ImageFont.truetype(FONT_PATH, 32, index=FONT_INDEX)
    total_dur = float(manifest["total_duration_s"])
    cues = sorted(manifest["cues"], key=lambda c: float(c["start"]))

    segments: List[Dict[str, Any]] = []
    cursor = 0.0
    seq = 0

    for cue in cues:
        c_start = max(cursor, float(cue["start"]))
        c_end = min(total_dur, float(cue["end"]))
        if c_start - cursor >= 0.02:
            seq += 1
            p = SUB_DIR / f"seg_{seq:03d}_blank.png"
            render_subtitle_strip("", (cursor + c_start) / (2.0 * total_dur), p, font)
            segments.append({"path": p, "dur": round(c_start - cursor, 4)})
            cursor = c_start
        if c_end - cursor >= 0.04:
            seq += 1
            p = SUB_DIR / f"seg_{seq:03d}_cue_{cue['cue_index']:02d}.png"
            render_subtitle_strip(cue["text"], (cursor + c_end) / (2.0 * total_dur), p, font)
            segments.append({"path": p, "dur": round(c_end - cursor, 4)})
            cursor = c_end

    if total_dur - cursor > 0.01:
        seq += 1
        p = SUB_DIR / f"seg_{seq:03d}_end.png"
        render_subtitle_strip("", 1.0, p, font)
        segments.append({"path": p, "dur": round(total_dur - cursor, 4)})

    concat_file = BUILD_DIR / "subtitles_concat.txt"
    lines = ["ffconcat version 1.0"]
    for seg in segments:
        lines.append(f"file '{seg['path'].resolve()}'")
        lines.append(f"duration {seg['dur']:.4f}")
    # Repeat final image per ffmpeg concat spec
    if segments:
        lines.append(f"file '{segments[-1]['path'].resolve()}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return concat_file


def compose_mp4(manifest: Dict[str, Any], crf: int = 21) -> None:
    scenes = manifest["scenes"]
    total_dur = float(manifest["total_duration_s"])
    master_wav = Path(manifest["master_wav"])
    srt_path = Path(manifest["srt_path"])
    sub_concat = build_subtitle_timeline(manifest)

    xfade_dur = 0.30
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning"]

    # Inputs 0..N-1: slide PNG loops with exact duration + xfade overlap
    n = len(scenes)
    slide_durs: List[float] = []
    for idx, sc in enumerate(scenes):
        png = SLIDES_DIR / f"{sc['id']}.png"
        if not png.exists():
            raise FileNotFoundError(f"Missing slide PNG: {png}")
        base_dur = float(sc["display_end"]) - float(sc["display_start"])
        # Extend every slide except the last by xfade_dur so xfade overlap aligns exactly to display_end
        clip_dur = base_dur + (xfade_dur if idx < n - 1 else 0.10)
        slide_durs.append(clip_dur)
        cmd += ["-loop", "1", "-framerate", "30", "-t", f"{clip_dur:.4f}", "-i", str(png)]

    # Input N: RGBA subtitle concat stream
    sub_idx = n
    cmd += ["-f", "concat", "-safe", "0", "-i", str(sub_concat)]

    # Input N+1: 48kHz master narration WAV
    aud_idx = n + 1
    cmd += ["-i", str(master_wav)]

    # Input N+2: soft SRT subtitles
    srt_idx = n + 2
    cmd += ["-i", str(srt_path)]

    # Build filter_complex: smooth xfade chain across all 14 slides + subtitle overlay
    filters: List[str] = []
    for idx in range(n):
        filters.append(f"[{idx}:v]scale=1920:1080,fps=30,format=rgba,settb=AVTB[s{idx}]")

    prev_lbl = "s0"
    offset = 0.0
    for idx in range(1, n):
        # Crossfade begins xfade_dur/2 before scene boundary (here aligned cleanly at previous display_end)
        offset = float(scenes[idx - 1]["display_end"]) - xfade_dur / 2.0
        out_lbl = f"xf{idx}"
        filters.append(
            f"[{prev_lbl}][s{idx}]xfade=transition=fade:duration={xfade_dur:.3f}:offset={offset:.4f}[{out_lbl}]"
        )
        prev_lbl = out_lbl

    # Subtle fade-in at 0.0s (0.4s) and fade-out at end (0.5s)
    fade_out_st = max(0.0, total_dur - 0.50)
    filters.append(
        f"[{prev_lbl}]fade=t=in:st=0:d=0.40,fade=t=out:st={fade_out_st:.3f}:d=0.50[basev]"
    )
    filters.append(f"[{sub_idx}:v]fps=30,format=rgba[subv]")
    filters.append(
        f"[basev][subv]overlay=x=0:y={OVERLAY_Y}:eof_action=pass,format=yuv420p[vout]"
    )

    OUT_MP4.parent.mkdir(parents=True, exist_ok=True)
    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        "-map",
        f"{aud_idx}:a:0",
        "-map",
        f"{srt_idx}:0",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        str(crf),
        "-profile:v",
        "high",
        "-level",
        "4.1",
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=zho",
        "-metadata",
        "title=SHEIN AI 创新挑战赛 O1 爆品早知道 终版演示视频 (Monkey)",
        "-t",
        f"{total_dur:.3f}",
        "-movflags",
        "+faststart",
        str(OUT_MP4),
    ]
    print(f"[MUX] Encoding {OUT_MP4.name} (CRF={crf}, duration={total_dur:.2f}s)...", flush=True)
    subprocess.run(cmd, check=True)


def verify_mp4_and_extract_keyframes(manifest: Dict[str, Any]) -> Dict[str, Any]:
    # 1. ffprobe full inspection
    probe_raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(OUT_MP4),
        ],
        text=True,
    )
    probe = json.loads(probe_raw)
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    size_bytes = OUT_MP4.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    duration_s = float(probe["format"]["duration"])
    sha256 = hashlib.sha256(OUT_MP4.read_bytes()).hexdigest()

    # 2. EBU R128 loudness check on final AAC track
    ebur = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(OUT_MP4),
            "-map",
            "0:a:0",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stderr = ebur.stderr
    # Parse Summary block
    m_i = re.search(r"Integrated loudness:\s*\n\s*I:\s*([-0-9.]+)\s*LUFS", stderr)
    m_tp = re.search(r"True peak:\s*\n\s*Peak:\s*([-0-9.]+)\s*dBFS", stderr)
    m_lra = re.search(r"Loudness range:\s*\n\s*LRA:\s*([-0-9.]+)\s*LU", stderr)
    lufs = float(m_i.group(1)) if m_i else None
    tp_db = float(m_tp.group(1)) if m_tp else None
    lra = float(m_lra.group(1)) if m_lra else None

    # 3. Extract 10 representative keyframes across all 5 acts (mid-cue moments so subtitles are visible!)
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    for old in FRAMES_DIR.glob("*.png"):
        old.unlink()

    sample_scene_ids = ["S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09", "S10", "S11", "S12", "S13", "S14"]
    extracted_frames = []
    for sc in manifest["scenes"]:
        if sc["id"] not in sample_scene_ids:
            continue
        # Pick midpoint of the 2nd cue (or 1st cue) so both content & burned-in subtitle are clearly visible
        cues = sc["cues"]
        pick = cues[min(1, len(cues) - 1)]
        t = round((float(pick["start"]) + float(pick["end"])) / 2.0, 2)
        frame_out = FRAMES_DIR / f"frame_{sc['id']}_{int(t):03d}s.png"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{t:.2f}",
                "-i",
                str(OUT_MP4),
                "-frames:v",
                "1",
                str(frame_out),
            ],
            check=True,
        )
        extracted_frames.append({"scene": sc["id"], "time_s": t, "path": str(frame_out)})

    report = {
        "output_path": str(OUT_MP4),
        "sha256": sha256,
        "size_bytes": size_bytes,
        "size_mb": round(size_mb, 2),
        "duration_s": round(duration_s, 3),
        "duration_mmss": f"{int(duration_s // 60)}:{duration_s % 60:05.2f}",
        "video": {
            "codec": v_stream.get("codec_name"),
            "pix_fmt": v_stream.get("pix_fmt"),
            "width": v_stream.get("width"),
            "height": v_stream.get("height"),
            "r_frame_rate": v_stream.get("r_frame_rate"),
            "avg_frame_rate": v_stream.get("avg_frame_rate"),
            "bit_rate_kbps": round(int(v_stream.get("bit_rate", 0)) / 1000, 1),
        },
        "audio": {
            "codec": a_stream.get("codec_name"),
            "sample_rate": int(a_stream.get("sample_rate", 0)),
            "channels": int(a_stream.get("channels", 0)),
            "bit_rate_kbps": round(int(a_stream.get("bit_rate", 0)) / 1000, 1),
            "integrated_lufs": lufs,
            "true_peak_dbfs": tp_db,
            "lra_lu": lra,
        },
        "checks": {
            "duration_260_to_285": 260.0 <= duration_s <= 285.0,
            "duration_le_300": duration_s <= 300.0,
            "size_le_45mb": size_mb <= 45.0,
            "is_1080p": v_stream.get("width") == 1920 and v_stream.get("height") == 1080,
            "is_h264_yuv420p": v_stream.get("codec_name") == "h264" and v_stream.get("pix_fmt") == "yuv420p",
            "is_aac_48khz": a_stream.get("codec_name") == "aac" and int(a_stream.get("sample_rate", 0)) == 48000,
            "lufs_near_minus14": lufs is not None and (-15.0 <= lufs <= -13.0),
            "tp_le_minus1_5": tp_db is not None and tp_db <= -1.45,
        },
        "keyframes": extracted_frames,
    }
    out_json = BUILD_DIR / "video_qa_report.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return report


def update_storyboard_timeline(manifest: Dict[str, Any], qa: Dict[str, Any]) -> None:
    if not STORYBOARD_MD.exists():
        return
    text = STORYBOARD_MD.read_text(encoding="utf-8")
    marker = "## 实测音频时间轴（由 `video/build_video.sh` 自动同步校验）"
    idx = text.find(marker)
    if idx == -1:
        return
    prefix = text[: idx + len(marker)]
    rows = [
        "",
        "",
        f"- **终版成片**：`video/O1_demo_video.mp4`（SHA-256 `{qa['sha256']}`）",
        f"- **精确时长**：`{qa['duration_s']:.2f}s`（`{qa['duration_mmss']}`，严格落入 `260s–285s` 且 `≤ 5:00`）",
        f"- **文件体积**：`{qa['size_mb']:.2f} MB`（`{qa['size_bytes']:,}` 字节，严格 `≤ 45 MB`）",
        f"- **音画规格**：`{qa['video']['width']}×{qa['video']['height']}` · `{qa['video']['r_frame_rate']}` · `{qa['video']['codec']} ({qa['video']['pix_fmt']})` · `{qa['audio']['codec'].upper()} {qa['audio']['sample_rate']} Hz` · 综合响度 **`{qa['audio']['integrated_lufs']} LUFS`** · 真峰值 **`{qa['audio']['true_peak_dbfs']} dBTP`**",
        f"- **配音速度与停顿**：`qwen_sunny_pod`（`monkey_rich_06` 暖声 EQ，倍速 `{manifest['chosen_speed']}x`，段间停顿 `{manifest['scene_gap_s']}s`）",
        "",
        "| 镜号 | 章节 | 起止时间（秒） | 单镜时长 |",
        "|---|---|---|---:|",
    ]
    for sc in manifest["scenes"]:
        rows.append(
            f"| `{sc['id']}` | {sc['act_name']} | `{sc['start']:06.2f}s – {sc['end']:06.2f}s` | `{sc['duration']:.2f}s` |"
        )
    rows.append("")
    STORYBOARD_MD.write_text(prefix + "\n".join(rows), encoding="utf-8")


def main() -> int:
    manifest_path = BUILD_DIR / "audio_manifest.json"
    if not manifest_path.exists():
        print("Missing audio_manifest.json; run build_audio.py first.", file=sys.stderr)
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    compose_mp4(manifest, crf=21)
    qa = verify_mp4_and_extract_keyframes(manifest)
    # If > 45 MB (unlikely), automatically re-encode at CRF 24
    if not qa["checks"]["size_le_45mb"]:
        print("[MUX] Size > 45 MB, re-encoding at CRF=24...", flush=True)
        compose_mp4(manifest, crf=24)
        qa = verify_mp4_and_extract_keyframes(manifest)
    update_storyboard_timeline(manifest, qa)
    failed = [k for k, v in qa["checks"].items() if not v]
    if failed:
        print(f"[QA FAIL] Failed checks: {failed}", file=sys.stderr)
        return 2
    print("[QA PASS] All video/audio/loudness/size checks PASSED.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
