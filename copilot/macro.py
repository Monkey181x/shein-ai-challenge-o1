"""Fetch category aggregates from exact public URLs after a robots check."""

import re
import time
import urllib.error
import urllib.request
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from .ledger import HEX, digest, is_timestamp, utcnow
from .network import BoundedIO, Deadline, is_timeout, read_response


AGENT = "SheinO1Macro"
GOV = "https://www.gov.cn/lianbo/202602/content_7059980.htm"
NBS = "https://www.stats.gov.cn/sj/zxfbhjd/202602/t20260228_1962662.html"
MOFCOM = "https://www.mofcom.gov.cn/xwfb/rcxwfb/art/2026/art_d2c29e2aacc94c4fb7265b4cf9a3357e.html"
SOURCES = {"gov": GOV}
# Diagnostics may fetch only the robots files of these candidates.
PROBES = {"nbs": NBS, "mofcom": MOFCOM}
ENUMS = {
    "main_cate": ("服饰鞋包", "家居日用", "数码车品", "美妆母婴", "运动玩具", "其他或未知"),
    "style_theme": ("未指定", "通勤", "运动", "休闲"),
    "season_scene": ("未指定", "常年", "春夏", "秋冬"),
    "region": ("中国大陆", "欧洲", "北美", "未指定"),
}
IDENTIFIER = re.compile(
    r"(?<![A-Za-z0-9])(?:H-\d+|[SG]\d+)(?![A-Za-z0-9])|"
    r"attr_vals|item_id|shop_id|supplier_id|supplier_region|cate_code|listing_batch|"
    r"baseline_scores|human_review_sample|shop_hist_monthly|test_public|train\.csv",
    re.I,
)
SIGNALS = {
    "服饰鞋包": "服装、鞋帽、针纺织品类",
    "家居日用": "日用品类",
    "美妆母婴": "化妆品类",
    "运动玩具": "体育、娱乐用品类",
}
SCOPE = "中国大陆限额以上单位品类零售额同比，部分覆盖分箱。数据为公开汇总，与赛题单品交易及批次日历无关。"
FAILURES = {"offline", "outside_coverage", "robots_http", "robots_invalid", "robots_denied",
            "probe_only", "source_http", "source_invalid", "timeout", "unavailable"}
IO = BoundedIO()
# Leave 250 ms for failure evidence assembly and local audit writes.
WORK_BUDGET = 4.75


def validate_query(query):
    if not isinstance(query, dict) or query.keys() != ENUMS.keys():
        raise ValueError("macro query rejected")
    for key, valid in ENUMS.items():
        value = query[key]
        if not isinstance(value, str) or IDENTIFIER.search(value) or value not in valid:
            raise ValueError("macro query rejected")
    return dict(query)


def query_for(category):
    return {"main_cate": category, "style_theme": "未指定", "season_scene": "未指定", "region": "中国大陆"}


def robots_url(source):
    return "https://" + urlsplit(source).netloc + "/robots.txt"


def parse_robots(url, raw):
    body = raw.decode("utf-8-sig")
    if not re.search(r"^\s*user-agent\s*:", body, re.I | re.M):
        raise ValueError("invalid robots")
    rp = RobotFileParser(url)
    rp.parse(body.splitlines())
    return rp


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def excerpt_direction(excerpt, category):
    term = SIGNALS.get(category)
    if not term:
        raise ValueError("unknown aggregate")
    match = re.fullmatch(re.escape(term) + r"(增长|下降)(\d+(?:\.\d+)?)%", excerpt)
    if not match:
        raise ValueError("invalid excerpt")
    return ("neutral" if float(match[2]) == 0 else
            "positive" if match[1] == "增长" else "negative")


def read_url(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=5) as response:
        return read_response(response, limit)


def collect(query, name="gov", *, offline=False):
    deadline = time.monotonic() + WORK_BUDGET
    query = validate_query(query)
    source = {**SOURCES, **PROBES}[name]
    robot = robots_url(source)
    progress = {}
    evidence = dict(source_url=source, robots_url=robot, robots_ok=None, robots_sha256=None,
                    robots_body=None, robots_http_status=None, source_http_status=None,
                    event_time=None, fetched_at=None, excerpt=None, content_sha256=None,
                    excerpt_sha256=None, signal_direction=None, scope=None, query=query, failure=None)

    def ensure_time():
        if time.monotonic() >= deadline:
            raise Deadline

    def io():
        ensure_time()
        try:
            body = read_url(robot, 65536)
        except urllib.error.HTTPError as error:
            progress["robots_http_status"] = error.code
            return "robots_http"
        except ValueError:
            return "robots_invalid"
        ensure_time()
        progress["robots_http_status"] = 200
        try:
            rp = parse_robots(robot, body)
            allowed = rp.can_fetch(AGENT, source)
            progress.update(robots_body=body.decode("utf-8"), robots_sha256=digest(body), robots_ok=allowed)
        except ValueError:
            return "robots_invalid"
        if not allowed:
            return "robots_denied"
        if name in PROBES:
            return "probe_only"
        ensure_time()
        try:
            page = read_url(source, 512000)
        except urllib.error.HTTPError as error:
            progress["source_http_status"] = error.code
            return "source_http"
        except ValueError:
            return "source_invalid"
        ensure_time()
        progress["source_http_status"] = 200
        try:
            parser = TextParser()
            parser.feed(page.decode("utf-8"))
            visible = " ".join(" ".join(parser.parts).split())
            term = SIGNALS[query["main_cate"]]
            match = re.search(re.escape(term) + r"(?:增长|下降)\d+(?:\.\d+)?%", visible)
            if not match or "中华人民共和国2025年国民经济和社会发展统计公报" not in visible:
                return "source_invalid"
            excerpt = match[0]
            progress.update(event_time="2025-12-31", excerpt=excerpt, scope=SCOPE,
                            content_sha256=digest(page), excerpt_sha256=digest(excerpt.encode()),
                            signal_direction=excerpt_direction(excerpt, query["main_cate"]))
        except (KeyError, ValueError):
            return "source_invalid"
        return None

    if offline:
        failure = "offline"
    elif name in SOURCES and not (query["region"] == "中国大陆" and
                                  query["style_theme"] == query["season_scene"] == "未指定" and
                                  query["main_cate"] in SIGNALS):
        failure = "outside_coverage"
    else:
        try:
            ensure_time()
            failure = IO.run(io, deadline - time.monotonic())
            ensure_time()
        except Exception as error:
            failure = "timeout" if is_timeout(error) else "unavailable"
    evidence.update(progress)
    if failure:
        for key in ("event_time", "excerpt", "scope", "content_sha256", "excerpt_sha256", "signal_direction"):
            evidence[key] = None
    evidence.update(fetched_at=utcnow(), failure=failure)
    validate_evidence(evidence)
    return evidence


def validate_evidence(event):
    keys = {"source_url", "robots_url", "robots_ok", "robots_sha256", "robots_body",
            "robots_http_status", "source_http_status", "event_time", "fetched_at", "excerpt",
            "content_sha256", "excerpt_sha256", "signal_direction", "scope", "query", "failure"}
    if not isinstance(event, dict) or set(event) != keys:
        raise ValueError("invalid evidence schema")
    validate_query(event["query"])
    if (event["source_url"] not in (*SOURCES.values(), *PROBES.values())
            or event["robots_url"] != robots_url(event["source_url"]) or not is_timestamp(event["fetched_at"])):
        raise ValueError("invalid evidence provenance")
    if event["robots_body"] is not None:
        raw = event["robots_body"].encode()
        if (len(raw) > 65536 or event["robots_http_status"] != 200
                or event["robots_sha256"] != digest(raw)
                or event["robots_ok"] is not parse_robots(event["robots_url"], raw).can_fetch(AGENT, event["source_url"])):
            raise ValueError("invalid robots evidence")
    elif event["robots_sha256"] is not None or event["robots_ok"] is not None:
        raise ValueError("missing robots evidence")
    for status in ("robots_http_status", "source_http_status"):
        if event[status] is not None and (type(event[status]) is not int or not 100 <= event[status] <= 599):
            raise ValueError("invalid HTTP status")
    if event["failure"] is not None:
        if (event["failure"] not in FAILURES or
                any(event[key] is not None for key in ("event_time", "excerpt", "content_sha256",
                                                       "excerpt_sha256", "signal_direction", "scope"))):
            raise ValueError("invalid negative evidence")
        if event["failure"] == "robots_denied" and event["robots_ok"] is not False:
            raise ValueError("missing robots denial")
    elif not (event["source_url"] in SOURCES.values() and event["robots_ok"] is True and
              event["source_http_status"] == 200 and date.fromisoformat(event["event_time"]) == date(2025, 12, 31)
              and event["excerpt_sha256"] == digest(event["excerpt"].encode())
              and HEX.fullmatch(event["content_sha256"]) and event["scope"] == SCOPE
              and event["query"]["region"] == "中国大陆"
              and event["query"]["style_theme"] == event["query"]["season_scene"] == "未指定"
              and event["signal_direction"] == excerpt_direction(event["excerpt"], event["query"]["main_cate"])):
        raise ValueError("invalid positive evidence")
