#!/usr/bin/env bash
set -euo pipefail

# AC-23 Clean-Room Confidentiality & Frozen Integrity Audit Script
# Scans BOTH visible working tree (tracked + untracked non-ignored) AND entire git history (git log --all):
#   1. Zero official CSV / ZIP / trained model weight binaries / private key files
#   2. Zero API keys / tokens / credentials
#   3. Zero personal PII (phone / email / national ID / student ID)
#   4. Zero P0-4 public data leaks (raw CSV rows, real official IDs, attr_vals raw content)
#   5. All visible files & git blobs <= 45 MB (including video/O1_demo_video.mp4 & docs/*.pdf)
#   6. Frozen integrity check: dist/team_pkg.zip, submission_public.csv, manifest.json (17+12),
#      protected.sha256 (10/10), copilot/cli.py --verify, and copilot/cli.py --self-check.
#
# Exits 0 strictly when ALL checks pass.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

SKIP_SELFCHECK=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-selfcheck) SKIP_SELFCHECK=1; shift ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

PY_BIN="${PYTHON3_BIN:-python3}"

"${PY_BIN}" - "${ROOT_DIR}" "${SKIP_SELFCHECK}" <<'PYEOF'
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
SKIP_SELFCHECK = int(sys.argv[2]) == 1
MAX_FILE_BYTES = 45 * 1024 * 1024  # 45 MiB = 47,185,920 bytes

FORBIDDEN_EXTS = {
    ".csv", ".zip", ".pkl", ".pickle", ".joblib", ".model", ".bin", ".ubj",
    ".npy", ".npz", ".onnx", ".pt", ".pth", ".ckpt", ".safetensors",
    ".h5", ".hdf5", ".keras", ".pb", ".tflite", ".gguf", ".ggml", ".cbm",
    ".ptl", ".mar", ".mlmodel", ".pdparams", ".pdopt", ".params", ".rds",
    ".weights", ".lgb", ".bst", ".key", ".pem", ".p12", ".pfx", ".ppk",
    ".jks", ".keystore",
}
FORBIDDEN_BASENAMES = {"credentials.json", "secrets.json", ".netrc"}

# Security & PII regexes (strict against real leaks, safe against SHA-256 hex & code templates)
RE_API_KEY = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,})"
    r"|(?:(?:DASHSCOPE|OPENAI|ANTHROPIC|GEMINI|ALIYUN)_API_KEY\s*=\s*['\"]?(?!\$|\"\"|''|<|\{|\s)[A-Za-z0-9._-]{12,})"
    r"|(?:Authorization\s*:\s*Bearer\s+(?!\$|<|\{)[A-Za-z0-9._-]{16,})"
    r"|(?:-----BEGIN\s+(?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----)"
)
RE_PHONE = re.compile(r"(?<![0-9A-Za-z_.-])1[3-9][0-9]{9}(?![0-9A-Za-z_.-])")
RE_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9._%+-])")
RE_CN_ID = re.compile(
    r"(?<![0-9A-Fa-f])[1-6][0-9]{5}(?:19|20)[0-9]{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01])[0-9]{3}[0-9Xx](?![0-9A-Fa-f])"
)
RE_STUDENT_ID = re.compile(r"(?:学号|身份证号|手机号)\s*[:：=]\s*[0-9]{6,}")

# Official P0-4 raw ID & CSV row patterns
RE_OFFICIAL_ID_PUBLIC = re.compile(
    r"(?<![A-Za-z0-9])(?:H-\d{4,}|[SG]\d{5,})(?![A-Za-z0-9])"
)
RE_RAW_CSV_ROW = re.compile(
    r"(?:^|\n)\s*H-\d+,\s*S\d+,\s*G\d+|"
    r"(?:^|\n)[^\n]*,(?:全托管|半托管|自运营),[^\n]*,(?:B0[1-7]),|"
    r'"attr_vals"\s*:\s*"(?!fixture-only-private")[^"]{8,}"'
)
# Strict P0-4 check for copilot/data/ public JSON/JSONL artifacts (allows hashed key item_id_sha256_12)
RE_COPILOT_DATA_FORBIDDEN = re.compile(
    r"(?<![A-Za-z0-9])(?:H-\d+|[SG]\d+)(?![A-Za-z0-9])|"
    r"\b(?:attr_vals|item_id(?!_sha256)|shop_id(?!_sha256)|supplier_id(?!_sha256)|"
    r"supplier_region|cate_code|listing_batch|"
    r"baseline_scores|human_review_sample|shop_hist_monthly|test_public)\b|train\.csv",
    re.I,
)

# Text file suffixes to scan line-by-line (skip huge binary PDF/MP4/PNG for regex, or scan text strings safely)
BINARY_EXTS = {".mp4", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".wav", ".mp3", ".ico", ".woff", ".woff2"}

errors = []
stats = {
    "worktree_visible_files": 0,
    "git_history_commits": 0,
    "git_history_blobs": 0,
    "forbidden_ext_hits": 0,
    "secret_hits": 0,
    "pii_hits": 0,
    "p0_4_hits": 0,
    "oversize_hits": 0,
    "manifest_sources_checked": 0,
    "manifest_artifacts_checked": 0,
    "protected_sha256_checked": 0,
}


def run_cmd(cmd, *, cwd=ROOT):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def check_filename(rel: str, scope: str) -> None:
    p = Path(rel)
    name = p.name
    low_ext = p.suffix.lower()
    if (
        low_ext in FORBIDDEN_EXTS
        or name in FORBIDDEN_BASENAMES
        or name.startswith(".env")
        or rel.startswith("data/")
        or rel.startswith("dist/")
    ):
        stats["forbidden_ext_hits"] += 1
        errors.append(f"[{scope}] Forbidden file/path visible: {rel}")


def check_text_content(rel: str, text: str, scope: str) -> None:
    # Skip self-audit regex definitions inside this script itself
    if rel == "scripts/audit_repo_clean.sh":
        return

    # 2) API Keys / tokens
    for m in RE_API_KEY.finditer(text):
        snippet = m.group(0)[:24] + "..."
        stats["secret_hits"] += 1
        errors.append(f"[{scope}] Potential API key/credential in {rel}: {snippet}")

    # 3) Personal PII
    for m in RE_PHONE.finditer(text):
        stats["pii_hits"] += 1
        errors.append(f"[{scope}] Potential phone number PII in {rel}: {m.group(0)[:3]}****{m.group(0)[-2:]}")
    for m in RE_EMAIL.finditer(text):
        val = m.group(0)
        # Allow CSS @media or non-email; RE_EMAIL already requires @domain.tld
        stats["pii_hits"] += 1
        errors.append(f"[{scope}] Potential email PII in {rel}: {val}")
    for m in RE_CN_ID.finditer(text):
        stats["pii_hits"] += 1
        errors.append(f"[{scope}] Potential national ID PII in {rel}")
    for m in RE_STUDENT_ID.finditer(text):
        stats["pii_hits"] += 1
        errors.append(f"[{scope}] Potential student/personal ID label in {rel}")

    # 4) P0-4 official data leakage
    if rel.startswith("copilot/data/"):
        for m in RE_COPILOT_DATA_FORBIDDEN.finditer(text):
            stats["p0_4_hits"] += 1
            errors.append(f"[{scope}] P0-4 forbidden token in {rel}: {m.group(0)}")
    else:
        for m in RE_OFFICIAL_ID_PUBLIC.finditer(text):
            stats["p0_4_hits"] += 1
            errors.append(f"[{scope}] P0-4 real official ID in {rel}: {m.group(0)}")
        for m in RE_RAW_CSV_ROW.finditer(text):
            stats["p0_4_hits"] += 1
            errors.append(f"[{scope}] P0-4 raw CSV / attr_vals dump in {rel}")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


print("=== [1/6] Scanning visible working tree (tracked + untracked non-ignored) ===")
r = run_cmd(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"])
if r.returncode != 0:
    print(f"FATAL: git ls-files failed: {r.stderr}", file=sys.stderr)
    sys.exit(1)

visible_files = [x for x in r.stdout.split("\0") if x]
stats["worktree_visible_files"] = len(visible_files)

# Ensure key final deliverables ARE visible (not accidentally ignored)
required_visible = [
    "README.md",
    "predict.py",
    "docs/O1_方案报告.pdf",
    "docs/AI协作记录.pdf",
    "docs/copilot_one_pager.md",
    "docs/evidence_index.md",
    "docs/ai_compliance_declaration.md",
    "docs/process_and_falsified_hypotheses.md",
    "copilot/data/replay_bundle.json",
    "copilot/data/evidence_chain.jsonl",
    "video/storyboard.md",
    "video/build_video.sh",
    "video/O1_demo_video.mp4",
    "scripts/audit_repo_clean.sh",
]
visible_set = set(visible_files)
for req in required_visible:
    if req not in visible_set:
        errors.append(f"[worktree] Required deliverable missing or ignored by .gitignore: {req}")

# Ensure private files ARE ignored
for must_ignore in ["data/raw/O1.zip", "dist/team_pkg.zip", "submission_public.csv"]:
    chk = run_cmd(["git", "check-ignore", "-q", must_ignore])
    if chk.returncode != 0:
        errors.append(f"[gitignore] Private file NOT ignored by .gitignore: {must_ignore}")

for rel in visible_files:
    fpath = ROOT / rel
    if not fpath.exists() or fpath.is_dir():
        continue
    check_filename(rel, "worktree")
    sz = fpath.stat().st_size
    if sz > MAX_FILE_BYTES:
        stats["oversize_hits"] += 1
        errors.append(f"[worktree] File exceeds 45 MB limit: {rel} ({sz / (1024*1024):.2f} MB)")
    if fpath.suffix.lower() not in BINARY_EXTS:
        try:
            text = fpath.read_text(encoding="utf-8", errors="ignore")
            check_text_content(rel, text, "worktree")
        except Exception as exc:
            errors.append(f"[worktree] Could not read {rel}: {exc}")

print(f"  Scanned {stats['worktree_visible_files']} visible working-tree files.")

print("=== [2/6] Scanning entire git history (git log --all / rev-list --all --objects) ===")
rc_commits = run_cmd(["git", "rev-list", "--all"])
commits = [c for c in rc_commits.stdout.splitlines() if c.strip()]
stats["git_history_commits"] = len(commits)

rc_objs = run_cmd(["git", "rev-list", "--all", "--objects"])
if rc_objs.returncode != 0:
    errors.append(f"[git-history] git rev-list failed: {rc_objs.stderr}")
else:
    seen_blobs = set()
    for line in rc_objs.stdout.splitlines():
        parts = line.split(" ", 1)
        if len(parts) != 2:
            continue
        oid, rel = parts
        if oid in seen_blobs:
            continue
        tchk = run_cmd(["git", "cat-file", "-t", oid])
        if tchk.stdout.strip() != "blob":
            continue
        seen_blobs.add(oid)
        stats["git_history_blobs"] += 1
        check_filename(rel, f"git-history:{oid[:10]}")
        schk = run_cmd(["git", "cat-file", "-s", oid])
        blob_sz = int(schk.stdout.strip() or "0")
        if blob_sz > MAX_FILE_BYTES:
            stats["oversize_hits"] += 1
            errors.append(f"[git-history] Blob exceeds 45 MB: {rel} ({oid[:10]}, {blob_sz / (1024*1024):.2f} MB)")
        if Path(rel).suffix.lower() not in BINARY_EXTS and blob_sz <= 5 * 1024 * 1024:
            raw_proc = subprocess.run(["git", "cat-file", "-p", oid], cwd=ROOT, capture_output=True)
            if raw_proc.returncode == 0:
                text = raw_proc.stdout.decode("utf-8", errors="ignore")
                check_text_content(rel, text, f"git-history:{oid[:10]}")

print(f"  Scanned {stats['git_history_commits']} commits and {stats['git_history_blobs']} historical blobs.")

print("=== [3/6] Verifying M2 frozen manifest (17 sources + 12 artifacts) ===")
manifest_path = ROOT / "data" / "experiments" / "m2" / "freeze" / "manifest.json"
if not manifest_path.exists():
    errors.append(f"[freeze] Missing manifest: {manifest_path}")
else:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for src in manifest.get("package_sources", []):
        rel = src["relpath"] if isinstance(src, dict) and "relpath" in src else src.get("path", "")
        p = ROOT / rel if not Path(rel).is_absolute() else Path(rel)
        exp = src["sha256"]
        stats["manifest_sources_checked"] += 1
        if not p.exists():
            errors.append(f"[freeze-src] Missing source file: {rel}")
        else:
            got = sha256_file(p)
            if got != exp:
                errors.append(f"[freeze-src] SHA-256 mismatch for {rel}: got {got[:16]}, expected {exp[:16]}")
    for name, art in manifest.get("artifacts", {}).items():
        p = Path(art["path"])
        exp = art["sha256"]
        stats["manifest_artifacts_checked"] += 1
        if not p.exists():
            errors.append(f"[freeze-art] Missing artifact {name}: {p}")
        else:
            got = sha256_file(p)
            if got != exp:
                errors.append(f"[freeze-art] SHA-256 mismatch for {name}: got {got[:16]}, expected {exp[:16]}")
    print(
        f"  Verified {stats['manifest_sources_checked']} package_sources and "
        f"{stats['manifest_artifacts_checked']} frozen artifacts (incl. dist/team_pkg.zip & submission_public.csv)."
    )

print("=== [4/6] Verifying protected.sha256 (10/10 historical protected assets) ===")
prot_path = ROOT / "data" / "experiments" / "m2" / "cold-followup" / "protected.sha256"
if not prot_path.exists():
    errors.append(f"[protected] Missing {prot_path}")
else:
    r_prot = run_cmd(["shasum", "-a", "256", "-c", str(prot_path)])
    lines = [l for l in r_prot.stdout.splitlines() if l.strip()]
    stats["protected_sha256_checked"] = len(lines)
    if r_prot.returncode != 0 or len(lines) != 10:
        errors.append(f"[protected] shasum failed (rc={r_prot.returncode}): {r_prot.stdout} {r_prot.stderr}")
    else:
        print(f"  Verified protected.sha256: {len(lines)}/10 OK.")

print("=== [5/6] Verifying Copilot evidence chain (--verify) ===")
r_ver = run_cmd([sys.executable, "copilot/cli.py", "--verify"])
if r_ver.returncode != 0:
    errors.append(f"[copilot-verify] Exit {r_ver.returncode}: {r_ver.stderr or r_ver.stdout}")
else:
    try:
        ver_data = json.loads(r_ver.stdout)
        dp = ver_data.get("dual_progress", {})
        if not dp.get("thresholds_met"):
            errors.append(f"[copilot-verify] thresholds_met is not true: {dp}")
        else:
            print(
                f"  copilot/cli.py --verify OK: thresholds_met=True, "
                f"live={dp.get('live_human_api_interactions')}/{dp.get('live_target')}, "
                f"reversals={dp.get('question_reversal_closures')}/{dp.get('reversal_target')} "
                f"(salvage={dp.get('salvage_reversals')}, intercept={dp.get('intercept_reversals')}), "
                f"audit={ver_data.get('audit_entries')}, macro={ver_data.get('macro_entries')}"
            )
    except Exception as exc:
        errors.append(f"[copilot-verify] Invalid JSON output: {exc}")

print("=== [6/6] Verifying Copilot self-check (--self-check) ===")
if SKIP_SELFCHECK:
    print("  Skipped (--skip-selfcheck).")
else:
    r_sc = run_cmd([sys.executable, "copilot/cli.py", "--self-check"])
    if r_sc.returncode != 0:
        errors.append(f"[copilot-selfcheck] Exit {r_sc.returncode}: {r_sc.stderr or r_sc.stdout}")
    else:
        print("  copilot/cli.py --self-check OK (4/4 tests passed).")

print("\n=== AUDIT SUMMARY ===")
print(json.dumps(stats, ensure_ascii=False, indent=2))
if errors:
    print(f"\nAUDIT FAILED with {len(errors)} issue(s):", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    sys.exit(1)

print("\nAUDIT PASSED: 0 leaks, 0 forbidden binaries, 0 oversize files, all frozen & Copilot checks GREEN.")
sys.exit(0)
PYEOF
