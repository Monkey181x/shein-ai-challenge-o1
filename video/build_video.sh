#!/usr/bin/env bash
set -euo pipefail

# Reproducible M4 demo video build pipeline for SHEIN AI O1 (Team: Monkey).
# - Stores all intermediate audio, slides, subtitle strips, and QA keyframes under
#   data/logs/m4_video_build/ (gitignored via /data/).
# - Outputs only the final deliverable video/O1_demo_video.mp4 (<= 45 MB, <= 5:00).
# - Reads DASHSCOPE_API_KEY silently from env or ~/.zshrc inside a no-echo subshell
#   when synthesizing fresh audio; never prints or logs credentials.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SHARED_TTS_PY="/Users/monkey/Projects/shared-tts/.venv/bin/python"
SYS_PY="${PYTHON3_BIN:-python3}"

FORCE_SYNTH=0
SKIP_AUDIO=0
SPEED_ARG=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force-synth) FORCE_SYNTH=1; shift ;;
    --skip-audio)  SKIP_AUDIO=1; shift ;;
    --speed)       SPEED_ARG=(--speed "$2"); shift 2 ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

mkdir -p "${ROOT_DIR}/data/logs/m4_video_build"

if [[ "${SKIP_AUDIO}" -eq 0 ]]; then
  echo "[1/3] Synthesizing / assembling 48kHz qwen_sunny_pod (-14 LUFS) narration..."
  AUDIO_ARGS=()
  if [[ "${FORCE_SYNTH}" -eq 1 ]]; then
    AUDIO_ARGS+=(--force-synth)
  fi
  if [[ ${#SPEED_ARG[@]} -gt 0 ]]; then
    AUDIO_ARGS+=("${SPEED_ARG[@]}")
  fi
  zsh -fc '
    unsetopt xtrace verbose
    if [[ -z "${DASHSCOPE_API_KEY:-}" && -f "$HOME/.zshrc" ]]; then
      source "$HOME/.zshrc" >/dev/null 2>&1 || true
    fi
    exec "$@"
  ' -- "${SHARED_TTS_PY}" "${ROOT_DIR}/video/build_audio.py" ${AUDIO_ARGS[@]+"${AUDIO_ARGS[@]}"}
fi

echo "[2/3] Rendering 14 x 1920x1080 HTML/SVG slides via headless Chrome..."
"${SYS_PY}" "${ROOT_DIR}/video/build_slides.py"

echo "[3/3] Composing 1080p 30fps H.264 + 48kHz AAC video/O1_demo_video.mp4 & running QA..."
"${SHARED_TTS_PY}" "${ROOT_DIR}/video/compose_video.py"

echo "[DONE] Deliverable ready: ${ROOT_DIR}/video/O1_demo_video.mp4"
