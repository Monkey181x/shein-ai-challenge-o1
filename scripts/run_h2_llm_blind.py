#!/usr/bin/env python3
"""Run strictly leak-free real DashScope qwen-plus blind judgments on all 200 H2 samples."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from copilot.evaluation import H2_IDS, h2_predictions, prediction_binding, validate_seal
from copilot.evidence import ledgers
from copilot.ledger import utcnow
from copilot.llm import OPTIONS, endpoint
from copilot.macro import IDENTIFIER
from copilot.network import is_timeout, read_response


ALLOWED_HOSTS = {"dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com"}
WORKSPACE_HOST = re.compile(r"[a-z0-9-]+\.(?:[a-z]{2}-[a-z]+(?:-[0-9]+)?)\.maas\.aliyuncs\.com")
VALID_DECISIONS = {"放行", "驳回"}
VALID_MACRO_DIR = {"positive", "negative", "neutral"}
VALID_RISK_LEVEL = {"low", "medium", "high"}
VALID_CHECKS = set(OPTIONS)

SYSTEM_PROMPT = (
    "你是跨境快时尚电商新品上线审核买手顾问。你只能依据给定的脱敏分箱业务画像和合规公开宏观品类摘要，"
    "在不对称业务审核成本约束下给出独立审前判断。\n"
    "官方不对称审核成本矩阵（S/A/B/C/D 五档，S/A 为高潜热卖，C/D 为低销滞销）：\n"
    "- 放行成本：S=0, A=0, B=2, C=3, D=4\n"
    "- 驳回成本：S=12, A=8, B=2, C=0, D=0\n"
    "请严格权衡店铺资质/评分/历史/规模、素材完备度、属性覆盖度、价格带与比价可用性、合作模式及宏观品类增速：\n"
    "- 若综合判断具备中高潜或高误拒风险，应判「放行」；\n"
    "- 若综合判断素材/属性不足、店铺弱势或低销尾部风险显著高于高潜机会，应判「驳回」。\n"
    "严格返回合法 JSON 对象，不要包含 Markdown 代码块或任何额外说明，字段必须精确为：\n"
    '{"decision":"放行|驳回","macro_direction":"positive|negative|neutral",'
    '"risk_level":"low|medium|high","primary_check":"material|comparison|compliance|market",'
    '"risk_tip":"不超过40字的中文风险提示或核查要点"}\n'
    "其中 macro_direction 严格依据所给宏观快照填写（增长填 positive，下降填 negative，持平或未覆盖填 neutral）。"
)


def _build_user_prompt(row):
    prof = row["profile"]
    ctx = row["business_context"]
    macro = row["macro_snapshot"]
    if macro.get("failure") is None:
        macro_block = {
            "coverage": "covered",
            "event_time": macro["event_time"],
            "excerpt": macro["excerpt"],
            "signal_direction": macro["signal_direction"],
            "scope": macro["scope"],
        }
    else:
        macro_block = {
            "coverage": "outside_coverage",
            "note": "当前品类不在中国大陆公开统计公报覆盖范围内，按中性处理",
        }
    payload = {
        "sample_id": row["sample_id"],
        "desensitized_profile": {
            "category_group": prof["category_group"],
            "fulfillment_mode": prof["fulfillment_mode"],
            "price_band": prof["price_band"],
            "attribute_coverage": prof["attribute_coverage"],
            "assets_complete": "完备" if prof["assets_complete"] else "未完备",
            "shop_prior_status": prof["shop_prior_status"],
            "shop_level": ctx["shop_level"],
            "supplier_layer": ctx["supplier_layer"],
            "shop_score_group": ctx["shop_score_group"],
            "onsale_scale_group": ctx["onsale_scale_group"],
            "follow_scale_group": ctx["follow_scale_group"],
            "has_price_ref": "有站内比价" if ctx["has_price_ref"] else "无站内比价",
            "is_old_shop": "老店" if ctx["is_old_shop"] else "非老店",
            "is_fashion_shop": "时尚店" if ctx["is_fashion_shop"] else "非时尚店",
            "is_mid_price_shop": "中价店" if ctx["is_mid_price_shop"] else "非中价店",
        },
        "public_macro_snapshot": macro_block,
    }
    text = "请对以下脱敏新品画像做独立盲审裁决并仅输出 JSON：\n" + json.dumps(
        payload, ensure_ascii=False, sort_keys=True
    )
    if IDENTIFIER.search(text):
        raise ValueError(f"forbidden identifier in outbound prompt for {row['sample_id']}")
    return text


def _normalize_primary_check(raw_check):
    if not isinstance(raw_check, str) or not 1 <= len(raw_check.strip()) <= 64 or IDENTIFIER.search(raw_check):
        raise ValueError("invalid_primary_check")
    val = raw_check.strip().lower()
    if val in VALID_CHECKS:
        return val, False
    if any(k in val for k in ("attr", "material", "asset", "image", "desc", "detail", "spec", "info", "content")):
        return "material", True
    if any(k in val for k in ("price", "comp", "shop", "store", "scale", "score", "tier", "hist", "seller", "supplier")):
        return "comparison", True
    if any(k in val for k in ("macro", "market", "demand", "trend", "cate", "season", "region")):
        return "market", True
    if any(k in val for k in ("risk", "qual", "rule", "legal", "cert", "policy", "ship", "logis", "fulfill")):
        return "compliance", True
    return "compliance", True


def _parse_llm_json(content, api_key):
    if not isinstance(content, str) or not content.strip() or len(content) > 2048:
        raise ValueError("invalid_content_length")
    if api_key in content:
        raise ValueError("secret_echo_rejected")
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    obj = json.loads(cleaned)
    if not isinstance(obj, dict):
        raise ValueError("non_dict_json")
    expected_keys = {"decision", "macro_direction", "risk_level", "primary_check", "risk_tip"}
    if set(obj) != expected_keys:
        raise ValueError("schema_keys_mismatch")
    if obj["decision"] not in VALID_DECISIONS:
        raise ValueError("invalid_decision")
    if obj["macro_direction"] not in VALID_MACRO_DIR:
        raise ValueError("invalid_macro_direction")
    if obj["risk_level"] not in VALID_RISK_LEVEL:
        raise ValueError("invalid_risk_level")
    norm_check, was_normalized = _normalize_primary_check(obj["primary_check"])
    tip = obj["risk_tip"]
    if not isinstance(tip, str) or not 1 <= len(tip.strip()) <= 120 or IDENTIFIER.search(tip):
        raise ValueError("invalid_risk_tip")
    parsed = {
        "decision": obj["decision"],
        "macro_direction": obj["macro_direction"],
        "risk_level": obj["risk_level"],
        "primary_check": norm_check,
        "risk_tip": tip.strip()[:80],
    }
    if was_normalized:
        parsed["primary_check_normalized"] = True
        parsed["raw_primary_check"] = obj["primary_check"].strip()[:64]
    return parsed


def _call_one(row, url, api_key, model, max_retries=4, timeout_s=30):
    user_prompt = _build_user_prompt(row)
    if api_key in user_prompt or api_key in SYSTEM_PROMPT or api_key in url or api_key in model:
        raise ValueError("credential_isolation_error")

    body = json.dumps({
        "model": model,
        "temperature": 0,
        "max_tokens": 180,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }, ensure_ascii=False).encode("utf-8")

    last_http = None
    last_status = "provider_failure"
    retry_delays = []
    start_total = time.monotonic()

    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": "Bearer " + api_key,
                "Content-Type": "application/json",
            },
        )
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as response:
                http_status = int(response.status)
                raw = read_response(response, 262144)
            latency_s = round(time.monotonic() - t0, 3)
            packet = json.loads(raw)
            content = packet["choices"][0]["message"]["content"]
            parsed = _parse_llm_json(content, api_key)
            usage = packet.get("usage") if isinstance(packet.get("usage"), dict) else {}
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            total_tokens = usage.get("total_tokens")
            for tok in (prompt_tokens, completion_tokens, total_tokens):
                if tok is not None and (type(tok) is not int or not 0 <= tok <= 1_000_000):
                    raise ValueError("invalid_token_usage")
            return {
                "sample_id": row["sample_id"],
                "mode": "h2_auto_blind",
                "fit_window": row["fit_window"],
                "main_cate": row["profile"]["category_group"],
                "model": model,
                "status": "ok",
                "http_status": http_status,
                "retries": attempt,
                "retry_delays_s": retry_delays,
                "latency_s": latency_s,
                "total_elapsed_s": round(time.monotonic() - start_total, 3),
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "at": utcnow(),
                **parsed,
            }
        except urllib.error.HTTPError as err:
            with err:
                last_http = int(err.code)
            last_status = f"http_{last_http}"
            retryable = last_http in {408, 429, 500, 502, 503, 504}
        except Exception as err:
            last_status = "timeout" if is_timeout(err) else "parse_or_network_error"
            retryable = True

        if not retryable or attempt >= max_retries:
            break
        delay = round((2 ** attempt) + random.uniform(0.1, 0.6), 2)
        retry_delays.append(delay)
        time.sleep(delay)

    return {
        "sample_id": row["sample_id"],
        "mode": "h2_auto_blind",
        "fit_window": row["fit_window"],
        "main_cate": row["profile"]["category_group"],
        "model": model,
        "status": last_status,
        "http_status": last_http,
        "retries": len(retry_delays),
        "retry_delays_s": retry_delays,
        "latency_s": None,
        "total_elapsed_s": round(time.monotonic() - start_total, 3),
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
        "at": utcnow(),
        "decision": None,
        "macro_direction": None,
        "risk_level": None,
        "primary_check": None,
        "risk_tip": None,
    }


def _verify_sealed_inputs(h2_dir, freeze_record_path):
    freeze_raw = freeze_record_path.read_bytes()
    freeze = json.loads(freeze_raw)
    blind_raw = (h2_dir / "blind.json").read_bytes()
    seal = json.loads((h2_dir / "seal.json").read_bytes())
    _, evidence = ledgers(h2_dir)
    evidence_rows = {row["sha256"]: row["event"] for row in evidence.records()}
    blind_rows = h2_predictions(json.loads(blind_raw), freeze["model_version"], evidence_rows)
    binding = prediction_binding(blind_raw, freeze_raw, blind_rows)
    validate_seal(seal, binding)
    return seal, freeze


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--h2-dir", type=Path, default=ROOT / "data/copilot/m3_h2")
    parser.add_argument("--freeze-record", type=Path, default=ROOT / "data/copilot/m2_freeze.json")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-retries", type=int, default=4)
    args = parser.parse_args()

    h2_dir = args.h2_dir.resolve()
    freeze_path = args.freeze_record.resolve()

    # 1. Verify sealed blind packet before touching the API.
    seal, freeze = _verify_sealed_inputs(h2_dir, freeze_path)

    # 2. Read credentials strictly from process environment.
    base_url = os.environ.get("OPENAI_BASE_URL", "").strip()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    model = os.environ.get("OPENAI_MODEL", "").strip()
    api_mode = os.environ.get("OPENAI_API_MODE", "").strip()
    if api_mode != "chat_completions" or not base_url or not api_key or not model:
        print("missing_or_invalid_env_configuration", file=sys.stderr)
        return 1
    url = endpoint(base_url, api_mode)
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.port not in (None, 443)
        or not (parts.hostname in ALLOWED_HOSTS or WORKSPACE_HOST.fullmatch(parts.hostname or ""))
        or not re.fullmatch(r"[!-~]{1,2048}", api_key)
        or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model)
    ):
        print("endpoint_or_model_validation_failed", file=sys.stderr)
        return 1

    profiles_packet = json.loads((h2_dir / "blind_profiles.json").read_bytes())
    rows = profiles_packet["rows"]
    assert [r["sample_id"] for r in rows] == list(H2_IDS), "blind_profiles order mismatch"

    jsonl_path = h2_dir / "llm_blind_results.jsonl"
    existing = {}
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("status") == "ok" and rec.get("sample_id") in H2_IDS:
                existing[rec["sample_id"]] = rec

    pending = [r for r in rows if r["sample_id"] not in existing]
    wall_t0 = time.monotonic()
    completed = dict(existing)

    if pending:
        with jsonl_path.open("a", encoding="utf-8") as log_file:
            with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 8))) as pool:
                future_map = {
                    pool.submit(_call_one, row, url, api_key, model, args.max_retries): row["sample_id"]
                    for row in pending
                }
                done_count = len(existing)
                for future in as_completed(future_map):
                    res = future.result()
                    completed[res["sample_id"]] = res
                    log_file.write(json.dumps(res, ensure_ascii=False, sort_keys=True) + "\n")
                    log_file.flush()
                    done_count += 1
                    if done_count % 25 == 0 or done_count == len(rows):
                        ok_so_far = sum(v["status"] == "ok" for v in completed.values())
                        print(
                            f"[h2_llm] progress={done_count}/{len(rows)} ok={ok_so_far} "
                            f"elapsed={round(time.monotonic() - wall_t0, 1)}s",
                            flush=True,
                        )

    wall_seconds = round(time.monotonic() - wall_t0, 3)
    ordered = [completed[sid] for sid in H2_IDS]

    results_packet = {
        "schema": "h2-llm-blind-v1",
        "mode": "h2_auto_blind",
        "model": model,
        "api_mode": api_mode,
        "sealed_at": seal["sealed_at"],
        "predictions_sha256": seal["predictions_sha256"],
        "freeze_record_sha256": seal["freeze_record_sha256"],
        "completed_at": utcnow(),
        "sample_count": len(ordered),
        "rows": ordered,
    }
    results_bytes = (json.dumps(results_packet, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    text = results_bytes.decode("utf-8")
    if api_key in text or IDENTIFIER.search(text):
        raise ValueError("leakage_detected_in_llm_results")

    out_results = h2_dir / "llm_blind_results.json"
    out_results.write_bytes(results_bytes)
    results_sha = sha256(results_bytes).hexdigest()

    ok_rows = [r for r in ordered if r["status"] == "ok"]
    latencies = sorted(r["latency_s"] for r in ok_rows if r["latency_s"] is not None)
    prompt_toks = sum(r["prompt_tokens"] or 0 for r in ok_rows)
    completion_toks = sum(r["completion_tokens"] or 0 for r in ok_rows)
    total_toks = sum(r["total_tokens"] or 0 for r in ok_rows)
    retry_samples = [r["sample_id"] for r in ordered if r["retries"] > 0]
    total_retries = sum(r["retries"] for r in ordered)

    summary = {
        "mode": "h2_auto_blind",
        "model": model,
        "api_mode": api_mode,
        "endpoint_host": parts.hostname,
        "sealed_at": seal["sealed_at"],
        "completed_at": results_packet["completed_at"],
        "llm_blind_results_sha256": results_sha,
        "attempted": len(ordered),
        "succeeded": len(ok_rows),
        "failed": len(ordered) - len(ok_rows),
        "http_200_count": sum(r["http_status"] == 200 for r in ordered),
        "success_rate": round(len(ok_rows) / len(ordered), 6),
        "retry_sample_count": len(retry_samples),
        "total_retries": total_retries,
        "wall_seconds": wall_seconds,
        "sum_request_latency_s": round(sum(latencies), 3),
        "mean_latency_s": round(sum(latencies) / len(latencies), 3) if latencies else None,
        "p50_latency_s": latencies[len(latencies) // 2] if latencies else None,
        "p95_latency_s": latencies[int((len(latencies) - 1) * 0.95)] if latencies else None,
        "max_latency_s": latencies[-1] if latencies else None,
        "prompt_tokens": prompt_toks,
        "completion_tokens": completion_toks,
        "total_tokens": total_toks,
        "decision_counts_blind": {
            "放行": sum(r["decision"] == "放行" for r in ok_rows),
            "驳回": sum(r["decision"] == "驳回" for r in ok_rows),
        },
        "macro_direction_counts": {
            d: sum(r["macro_direction"] == d for r in ok_rows) for d in ("positive", "negative", "neutral")
        },
        "risk_level_counts": {
            lvl: sum(r["risk_level"] == lvl for r in ok_rows) for lvl in ("low", "medium", "high")
        },
    }
    summary_path = h2_dir / "llm_api_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if len(ok_rows) == len(ordered) else 2


if __name__ == "__main__":
    raise SystemExit(main())
