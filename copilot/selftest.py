"""Offline preflight with a real loopback OpenAI-compatible test server."""

import json
import os
import re
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from .cases import IDS
from .evidence import ledgers, verify, verify_path
from .ledger import canonical
from .llm import LIVE, REPLAY, assist, endpoint
from .macro import collect, query_for, validate_query
from .priority import build_priority_queue
from .server import STATIC_DIR, Server


KEY = "local-probe-" + "sensitive-9f814d"
QUERY = query_for("服饰鞋包")


class Provider(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, self.headers.get("Authorization"), payload))
        check = KEY if self.path.startswith("/echo/") else json.dumps({"check": "market"})
        choice = {"message": {"content": check}} if self.path.endswith("/chat/completions") else {"text": check}
        response = {"choices": [choice], "usage": {"total_tokens": 54}}
        if self.path.startswith("/slow/"):
            time.sleep(22)
        if self.path.startswith("/denied/"):
            self.send_response(401, KEY)
            self.end_headers()
            self.wfile.write(KEY.encode())
            return
        if self.path.startswith("/redirect/"):
            self.send_response(307)
            self.send_header("Location", self.server.base + "/unexpected")
            self.end_headers()
            return
        data = b"{" if self.path.startswith("/parse/") else json.dumps(response).encode()
        try:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass


class FixtureCases:
    version = "v0"
    stage = "replay"
    bundle_sha256 = "a" * 64
    has_official_data = True
    priority_summary = {"priority_count": 28, "high_conflict_count": 12}

    def queue(self):
        return [
            {
                "case_id": case_id,
                "category": "服饰鞋包",
                "fulfillment_mode": "全托管",
                "in_priority_28": index < 28,
                "priority_rank": index + 1,
                "conflict_level": "高冲突" if index < 12 else "中冲突",
                "direction_role": "正向打捞临界款" if index % 2 == 0 else "反向拦截高危款",
            }
            for index, case_id in enumerate(IDS)
        ]

    def blind(self, case_id):
        return {
            "case_id": case_id,
            "profile": {"category_group": "服饰鞋包", "fulfillment_mode": "全托管", "assets_complete": True},
            "model": {
                "decision_margin": 0.1,
                "probabilities": {"S": 0.1, "A": 0.2, "B": 0.3, "C": 0.2, "D": 0.2},
                "attributions": [
                    {"feature": "已填属性数量", "margin_delta": 0.2},
                    {"feature": "关注与在售规模差", "margin_delta": -0.25},
                ],
            },
        }

    def reveal(self, case_id):
        return {"human_verdict": "放行", "machine_verdict": "驳回", "tier": "S"}

    def original(self, case_id):
        return {"item_id": "H-900", "attr_vals": "fixture-only-private"}


@contextmanager
def serve(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _http_post(server, action, data, token=None, origin=None, host=None):
    headers = {"Content-Type": "application/json", "Origin": origin or server.origin}
    if host:
        headers["Host"] = host
    if token:
        headers["X-Review-Session"] = token
    req = urllib.request.Request(server.origin + "/api/" + action,
                                 data=json.dumps(data).encode(), headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=4) as response:
            return response.status, response.headers, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, error.headers, json.loads(error.read())


class SelfTest(unittest.TestCase):
    def test_protocols_precedence_suffixes_failures_and_deadline(self):
        provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        provider.base = f"http://127.0.0.1:{provider.server_port}"
        provider.seen = []
        base = provider.base
        with serve(provider), patch.dict(os.environ, {"OPENAI_BASE_URL": base + "/env/v1/chat/completions/",
                  "OPENAI_API_KEY": KEY, "OPENAI_MODEL": "env-model", "OPENAI_API_MODE": "chat_completions"},
                  clear=True):
            self.assertEqual(assist(QUERY, {})["mode"], LIVE)
            self.assertEqual(assist(QUERY, {"base_url": base + "/ui/v1/completions///",
                                           "mode": "completions", "api_key": "local-ui-key",
                                           "model": "ui-model"})["check"], "market")
            first, second = provider.seen
            self.assertEqual(first[0], "/env/v1/chat/completions")
            self.assertTrue(first[1] == "Bearer " + KEY)
            self.assertEqual(first[2]["model"], "env-model")
            self.assertEqual(set(first[2]), {"model", "messages", "max_tokens", "temperature"})
            self.assertEqual(second[0], "/ui/v1/completions")
            self.assertTrue(second[1] == "Bearer local-ui-key")
            self.assertEqual(second[2]["model"], "ui-model")
            self.assertEqual(set(second[2]), {"model", "prompt", "max_tokens", "temperature"})
            prefix = 'Segment: '
            for body in (first[2]["messages"][0]["content"], second[2]["prompt"]):
                self.assertEqual(json.loads(body.split(prefix, 1)[1]), QUERY)
            self.assertEqual(endpoint(base + "/v1/completions", "chat_completions"), base + "/v1/chat/completions")
            for kind in ("denied", "parse", "echo", "redirect"):
                result = assist(QUERY, {"base_url": base + "/" + kind})
                self.assertEqual(result, {"mode": REPLAY, "status": "provider_failure", "check": None, "tokens": None})
            with patch("copilot.llm.urllib.request.urlopen",
                       side_effect=urllib.error.URLError(socket.timeout(KEY))):
                self.assertEqual(assist(QUERY, {}),
                                 {"mode": REPLAY, "status": "timeout", "check": None, "tokens": None})
            self.assertFalse(any(path == "/unexpected" for path, *_ in provider.seen))
            start = time.monotonic()
            result = assist(QUERY, {"base_url": base + "/slow"})
            elapsed = time.monotonic() - start
            self.assertEqual(result["status"], "timeout")
            self.assertTrue(19.5 <= elapsed <= 21.0, elapsed)
            print(f"Loopback provider timeout: {elapsed:.3f}s", flush=True)
        result = assist(QUERY, {"base_url": base, "api_key": KEY, "model": "test", "mode": "chat_completions"})
        self.assertEqual(result["status"], "provider_failure")

    def test_loopback_blind_and_ledger(self):
        with tempfile.TemporaryDirectory() as temp:
            audit, evidence = ledgers(Path(temp))
            cases = FixtureCases()
            server = Server(0, cases, audit, evidence, "preflight", offline=True)
            self.assertEqual(server.socket.family, socket.AF_INET)
            self.assertEqual(server.socket.getsockname()[0], "127.0.0.1")
            with serve(server), patch("copilot.macro.urllib.request.urlopen", side_effect=AssertionError("outbound")):
                def post(action, data, token=None, origin=None, host=None):
                    status, headers, body = _http_post(server, action, data, token, origin, host)
                    if status == 200:
                        self.assertEqual(headers["Cache-Control"], "no-store")
                    return status, body

                self.assertEqual(post("session", {}, origin="http://foreign.invalid")[0], 403)
                self.assertEqual(post("session", {}, host="foreign.invalid")[0], 403)
                _, first = post("session", {})
                _, second = post("session", {})
                self.assertEqual(len(first["queue"]), 40)
                self.assertEqual(first["progress"]["live_human_api_interactions"], 0)
                for case_id in IDS:
                    status, blind = post("open", {"case_id": case_id}, first["token"])
                    self.assertEqual(status, 200)
                    self.assertFalse({"revealed", "human_verdict", "tier", "original"} & blind.keys())
                token = first["token"]
                case = {"case_id": IDS[0]}
                self.assertEqual(post("original", case, token)[0], 409)
                self.assertEqual(post("review", {**case, "decision": "放行", "reason": "R99"}, token)[0], 400)
                self.assertEqual(post("question", {**case, "question": "查看H-900吗"}, token)[0], 400)
                self.assertEqual(post("stance", {**case, "decision": "放行"}, token)[0], 200)
                self.assertEqual(post("macro", case, token)[1]["evidence"]["failure"], "offline")
                status, asked = post("question", {**case, "question": "复查属性",
                                                  "config": {"api_key": KEY}}, token)
                self.assertEqual(status, 200)
                self.assertEqual(asked["comparison"]["b_decision"], "驳回")
                self.assertEqual(asked["questions"][0]["mode"], REPLAY)
                status, reviewed = post("review", {**case, "decision": "驳回", "reason": "R05",
                                                   "question_reversed": True}, token)
                self.assertEqual(status, 200)
                self.assertEqual(reviewed["review"]["mode"], "offline_replay")
                self.assertEqual(reviewed["progress"]["live_human_api_interactions"], 0)
                self.assertEqual(reviewed["revealed"]["tier"], "S")
                self.assertEqual(post("original", case, token)[1]["original"]["item_id"], "H-900")
                self.assertEqual(post("review", {**case, "decision": "驳回", "reason": "R05"}, token)[0], 409)
                self.assertNotIn("revealed", post("open", case, second["token"])[1])
                self.assertEqual(post("original", case, second["token"])[0], 409)
            result = verify(cases, audit, evidence)
            self.assertEqual(result["runs"]["preflight"]["changes_by_direction"]["放行→驳回"], 1)
            self.assertEqual(result["runs"]["preflight"]["recommendation_changes_by_direction"]["放行→驳回"], 1)
            self.assertEqual(result["dual_progress"]["live_human_api_interactions"], 0)
            self.assertEqual(result["dual_progress"]["completed_by_mode"]["offline_replay"], 1)
            chain_path = Path(temp) / "evidence_chain.jsonl"
            with chain_path.open("wb") as out:
                for row in evidence.records():
                    out.write(canonical({"ledger": "evidence", "record": row}) + b"\n")
                for row in audit.records():
                    out.write(canonical({"ledger": "audit", "record": row}) + b"\n")
            self.assertEqual(verify_path(cases, chain_path), result)
            content = audit.path.read_text() + evidence.path.read_text()
            self.assertFalse(any(value in content for value in (KEY, "H-900", "attr_vals", "复查属性")))
            with chain_path.open("ab") as stream:
                stream.write(b"{}\n")
            with self.assertRaises(ValueError):
                verify_path(cases, chain_path)
            with audit.path.open("ab") as stream:
                stream.write(b"{}")
            with self.assertRaises(ValueError):
                verify(cases, audit, evidence)

    def test_dual_progress_resume_static_and_zero_leakage(self):
        # 1. Static files must live under copilot/static with zero storage / CDN
        for filename in ("index.html", "app.js", "style.css"):
            raw = (STATIC_DIR / filename).read_text(encoding="utf-8")
            self.assertFalse(re.search(r"localStorage|sessionStorage|indexedDB|document\.cookie", raw))
            self.assertFalse(re.search(r"https?://", raw))

        # 2. Priority queue strictly rejects ground-truth keys
        with self.assertRaises(ValueError):
            build_priority_queue([{"case_id": "CASE-001", "tier": "S", "profile": {}, "model": {}}])

        # 3. Strict mode separation & resume across server restart with loopback live provider
        provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        provider.base = f"http://127.0.0.1:{provider.server_port}"
        provider.seen = []
        cases = FixtureCases()
        with tempfile.TemporaryDirectory() as temp, serve(provider), patch.dict(
            os.environ,
            {
                "OPENAI_BASE_URL": provider.base + "/v1",
                "OPENAI_API_KEY": KEY,
                "OPENAI_MODEL": "loopback-qwen",
                "OPENAI_API_MODE": "chat_completions",
            },
            clear=True,
        ):
            audit, evidence = ledgers(Path(temp))
            # Mechanism replay 40 record must NOT increment live_human_api
            mech_server = Server(0, cases, audit, evidence, "mechanism_replay_40", offline=True)
            with serve(mech_server):
                _, _, s0 = _http_post(mech_server, "session", {})
                tok0 = s0["token"]
                _http_post(mech_server, "open", {"case_id": IDS[0]}, tok0)
                _http_post(mech_server, "stance", {"case_id": IDS[0], "decision": "驳回"}, tok0)
                _http_post(mech_server, "question", {"case_id": IDS[0], "question": "遮蔽店铺历史反事实重算"}, tok0)
                st, _, rev = _http_post(
                    mech_server,
                    "review",
                    {"case_id": IDS[0], "decision": "放行", "reason": "R01", "question_reversed": True},
                    tok0,
                )
                self.assertEqual(st, 200)
                self.assertEqual(rev["review"]["mode"], "mechanism_replay_40")
                self.assertEqual(rev["progress"]["live_human_api_interactions"], 0)
                self.assertEqual(rev["progress"]["question_reversal_closures"], 0)

            # Buyer run with live loopback API increments both counters and survives restart
            buyer_server = Server(0, cases, audit, evidence, "buyer", offline=False)
            with serve(buyer_server):
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(buyer_server.origin + "/", timeout=4) as page:
                    self.assertEqual(page.status, 200)
                    self.assertIn("已达成 live_human_api 交互", page.read().decode("utf-8"))
                _, _, s1 = _http_post(buyer_server, "session", {})
                tok1 = s1["token"]
                _http_post(buyer_server, "open", {"case_id": IDS[1]}, tok1)
                _http_post(buyer_server, "stance", {"case_id": IDS[1], "decision": "驳回"}, tok1)
                st_q, _, q_view = _http_post(
                    buyer_server,
                    "question",
                    {"case_id": IDS[1], "question": "遮蔽店铺历史反事实重算"},
                    tok1,
                )
                self.assertEqual(st_q, 200)
                self.assertEqual(q_view["questions"][0]["mode"], LIVE)
                self.assertEqual(q_view["comparison"]["removed_feature"], "关注与在售规模差")
                st_r, _, r_view = _http_post(
                    buyer_server,
                    "review",
                    {"case_id": IDS[1], "decision": "放行", "reason": "R01", "question_reversed": True},
                    tok1,
                )
                self.assertEqual(st_r, 200)
                self.assertEqual(r_view["review"]["mode"], "live_human_api")
                self.assertEqual(r_view["progress"]["live_human_api_interactions"], 1)
                self.assertEqual(r_view["progress"]["question_reversal_closures"], 1)
                self.assertEqual(r_view["progress"]["salvage_reversals"], 1)
                self.assertEqual(r_view["progress"]["intercept_reversals"], 0)

            # Restart server on same log dir: counters resume accurately without mixing mechanism_replay_40
            resumed_server = Server(0, cases, audit, evidence, "buyer", offline=False)
            with serve(resumed_server):
                _, _, s2 = _http_post(resumed_server, "session", {})
                self.assertEqual(s2["progress"]["live_human_api_interactions"], 1)
                self.assertEqual(s2["progress"]["question_reversal_closures"], 1)
                self.assertEqual(s2["progress"]["completed_by_mode"]["mechanism_replay_40"], 1)
                self.assertEqual(s2["progress"]["completed_by_mode"]["live_human_api"], 1)

            verified = verify(cases, audit, evidence)
            self.assertEqual(verified["dual_progress"]["live_human_api_interactions"], 1)
            self.assertEqual(verified["dual_progress"]["question_reversal_closures"], 1)

    def test_macro_restrictions_and_deadline(self):
        for value in ("H-123", "S321", "G12", "item_id,attr_vals"):
            with self.assertRaises(ValueError):
                validate_query({**QUERY, "region": value})
        with self.assertRaises(ValueError):
            validate_query({**QUERY, "raw": ["fixture"]})
        calls = []

        def slow_robots(url, limit):
            calls.append(url)
            time.sleep(4.9)
            return b"User-agent: *\nAllow: /"

        with tempfile.TemporaryDirectory() as folder, patch("copilot.macro.read_url", side_effect=slow_robots):
            _, evidence = ledgers(Path(folder))
            start = time.monotonic()
            denied = collect(QUERY)
            evidence.append(denied)
            elapsed = time.monotonic() - start
            time.sleep(0.2)
        self.assertEqual(denied["failure"], "timeout")
        self.assertEqual(len(calls), 1)
        self.assertTrue(4.65 <= elapsed < 5.0, elapsed)
        print(f"Whole macro timeout including evidence append: {elapsed:.3f}s", flush=True)


def run():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SelfTest)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1
