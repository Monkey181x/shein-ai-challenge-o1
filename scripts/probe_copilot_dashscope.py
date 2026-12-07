#!/usr/bin/env python3
"""Probe only DashScope using synthetic inputs and print allowlisted results."""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from copilot.ledger import utcnow
from copilot.llm import LIVE, REPLAY, assist, endpoint
from copilot.network import BoundedIO, is_timeout, read_response


DEFAULT_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
HOSTS = {"dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com", "dashscope-us.aliyuncs.com"}
WORKSPACE_HOST = re.compile(r"[a-z0-9-]+\.(?:[a-z]{2}-[a-z]+(?:-[0-9]+)?)\.maas\.aliyuncs\.com")
PROMPT = "Reply exactly OK."
IO = BoundedIO()


def probe(base, key, model, mode):
    end = endpoint(base, mode)
    payload = {"model": model, "max_tokens": 4, "temperature": 0}
    if mode == "chat_completions":
        payload["messages"] = [{"role": "user", "content": PROMPT}]
    else:
        payload["prompt"] = PROMPT
    req = urllib.request.Request(end, data=json.dumps(payload).encode(), headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json",
    })
    start = time.monotonic()
    result = {"protocol": mode, "http": None, "status": "failure", "matches_expected": False, "tokens": None}

    def request():
        with urllib.request.urlopen(req, timeout=20) as response:
            return response.status, read_response(response, 32768)

    try:
        result["http"], body = IO.run(request, 20)
        packet = json.loads(body)
        choice = packet["choices"][0]
        answer = choice["message"]["content"] if mode == "chat_completions" else choice["text"]
        if not isinstance(answer, str) or key in answer:
            raise ValueError
        result["matches_expected"] = answer.strip() == "OK"
        usage = packet.get("usage")
        tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
        if type(tokens) is int and 0 <= tokens <= 1000000 and key not in str(tokens):
            result["tokens"] = tokens
        result["status"] = "compatible_response"
    except urllib.error.HTTPError as error:
        with error:
            result.update(http=error.code, status="http_rejected")
    except Exception as error:
        result["status"] = "timeout" if is_timeout(error) else "network_or_response_failure"
    result["seconds"] = round(time.monotonic() - start, 3)
    return result


def main():
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    base = os.environ.get("DASHSCOPE_BASE_URL", DEFAULT_BASE).strip()
    model = os.environ.get("DASHSCOPE_MODEL", "qwen-plus").strip()
    try:
        url = urlsplit(endpoint(base, "chat_completions"))
        if (not re.fullmatch(r"[!-~]{1,2048}", key) or
                not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model)
                or url.scheme != "https" or url.port not in (None, 443)
                or not (url.hostname in HOSTS or WORKSPACE_HOST.fullmatch(url.hostname))
                or url.path != "/compatible-mode/v1/chat/completions"
                or any(key in value for value in (PROMPT, base, model))):
            raise ValueError
        result = {"kind": "synthetic_connectivity_only", "at": utcnow(), "counts_towards_formal_evidence": False}
        result["protocols"] = [probe(base, key, model, mode) for mode in ("chat_completions", "completions")]
        query = {"main_cate": "其他或未知", "style_theme": "休闲", "season_scene": "常年", "region": "未指定"}
        config = dict(base_url=base, api_key=key, model=model, mode="chat_completions")
        start = time.monotonic()
        good = assist(query, config)
        result["copilot_chat"] = {"live": good["mode"] == LIVE, "status": good["status"],
                                  "tokens": good["tokens"], "seconds": round(time.monotonic() - start, 3)}
        invalid_key = "invalid-local-redaction-probe"
        failed_auth = probe(base, invalid_key, model, "chat_completions")
        result["invalid_auth_http"] = failed_auth["http"]
        bad = assist(query, {**config, "api_key": invalid_key})
        result["invalid_auth_sanitized"] = (
            bad == {"mode": REPLAY, "status": "provider_failure", "check": None, "tokens": None}
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception:
        print('{"status":"probe_configuration_or_execution_failed"}')
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
