"""Optional OpenAI-compatible selection of a local review checklist."""

import json
import os
import re
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from .macro import IDENTIFIER, validate_query
from .network import BoundedIO, is_timeout, read_response


REPLAY = "Deterministic Replay Mode"
LIVE = "LLM 辅助模式"
MODES = ("chat_completions", "completions")
OPTIONS = {
    "material": "先核对主图与详情素材是否满足类目规格。",
    "comparison": "先核对同类刊登、价格带及可比较的规格。",
    "compliance": "先核对目标市场所需资质、物流与标签。",
    "market": "先核对宏观信号的地区、品类和统计口径。",
}
CONFIG = dict(base_url="OPENAI_BASE_URL", api_key="OPENAI_API_KEY",
              model="OPENAI_MODEL", mode="OPENAI_API_MODE")
PROMPT = (
    "Select one first review checklist for the following enumerated market segment. "
    "There is no product-level context. Do not estimate demand or make a decision. "
    'Return exactly JSON {"check":"material|comparison|compliance|market"} '
    "with one listed value. No explanations. Segment: "
)
IO = BoundedIO()


def settings(override, environ=None):
    if environ is None:
        environ = os.environ
    if not isinstance(override, dict) or set(override) - CONFIG.keys():
        raise ValueError("invalid configuration")
    values = {}
    for name, env_name in CONFIG.items():
        value = override.get(name, "")
        if not isinstance(value, str) or len(value) > 2048:
            raise ValueError("invalid configuration")
        values[name] = value.strip() or environ.get(env_name, "").strip()
    return values


def endpoint(base, mode):
    if (mode not in MODES or len(base) > 2048
            or any(ord(char) <= 32 or ord(char) > 126 for char in base)
            or "?" in base or "#" in base or "\\" in base):
        raise ValueError("invalid configuration")
    parts = urlsplit(base)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or parts.port == 0 or (parts.scheme != "https" and
                not (parts.scheme == "http" and parts.hostname in {"127.0.0.1", "::1"}))):
        raise ValueError("invalid configuration")
    path = parts.path.rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if path.endswith(suffix):
            path = path[:-len(suffix)].rstrip("/")
            break
    suffix = "/chat/completions" if mode == "chat_completions" else "/completions"
    return urlunsplit((parts.scheme, parts.netloc, path + suffix, "", ""))


def assist(query, overrides, *, offline=False):
    def fallback(reason):
        return {"mode": REPLAY, "status": reason, "check": None, "tokens": None}

    if offline:
        return fallback("offline")
    try:
        config = settings(overrides)
        if not all(config.values()):
            return fallback("unconfigured")
        mode = config["mode"]
        key = config["api_key"]
        model = config["model"]
        url = endpoint(config["base_url"], mode)
        if (not re.fullmatch(r"[\x21-\x7e]{1,2048}", key) or not re.fullmatch(r"[\w.:/-]{1,256}", model)
                or IDENTIFIER.search(model) or IDENTIFIER.search(url)):
            raise ValueError
        prompt = PROMPT + json.dumps(validate_query(query), ensure_ascii=False, sort_keys=True)
        if any(key in value for value in (prompt, model, url)):
            # Avoid sending the credential anywhere except its Authorization header.
            raise ValueError
        payload = {"model": model, "max_tokens": 96, "temperature": 0}
        if mode == "chat_completions":
            payload["messages"] = [{"role": "user", "content": prompt}]
        else:
            payload["prompt"] = prompt
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={
            "Authorization": "Bearer " + key, "Content-Type": "application/json",
        })
    except Exception:
        return fallback("invalid_configuration")

    def request():
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.loads(read_response(response, 262144))
        choice = data["choices"][0]
        answer = choice["message"]["content"] if mode == "chat_completions" else choice["text"]
        if not isinstance(answer, str) or len(answer) > 256 or key in answer:
            raise ValueError
        value = json.loads(answer)
        if set(value) != {"check"} or value["check"] not in OPTIONS:
            raise ValueError
        usage = data.get("usage")
        tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
        return {"mode": LIVE, "status": "ok", "check": value["check"],
                "tokens": tokens if type(tokens) is int and 0 <= tokens <= 1000000
                and key not in str(tokens) else None}

    try:
        return IO.run(request, 20)
    except Exception as error:
        # Network status, response bodies, URLs, headers and exception messages
        # may contain credentials. Return only a fixed category.
        return fallback("timeout" if is_timeout(error) else "provider_failure")
