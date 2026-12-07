"""Blind review state, deterministic follow-ups and audit validation."""

import math
import re
import secrets
import threading

from .cases import IDS, REASONS
from .ledger import HEX, is_timestamp, utcnow
from .llm import LIVE, OPTIONS, REPLAY, assist
from .macro import IDENTIFIER, collect, query_for, validate_query


DECISIONS = {"放行", "驳回"}
RUNS = {"preflight", "buyer", "simulated", "mechanism_replay_40", "h2_auto_blind"}
CAPTURE_MODES = {"live_human_api", "offline_replay", "mechanism_replay_40", "h2_auto_blind"}
SHOP_HISTORY_FEATURES = frozenset({
    "关注与在售规模差", "在售规模带", "关注规模带", "当批店铺商品占比",
    "店铺历史命中率", "平滑历史命中率", "店铺历史规模", "店铺历史销售带",
    "店铺评分带", "店铺主营品类", "店铺前序决策边际", "店铺前序期望增益",
    "店铺前序热卖概率", "店铺前序低销概率", "店铺有历史", "此前训练店铺",
    "供应商前序期望增益", "供应商前序决策边际", "供应商前序热卖概率", "供应商前序低销概率",
})
PRICE_SUPPLY_FEATURES = frozenset({
    "参考价格", "当批同店价格偏离", "当批同类价格偏离", "同类相对价格",
    "主营价格偏离", "同类价格分位", "最近类目需求", "类目需求动能",
    "类目需求偏离", "当批类目供给", "当批类目商品占比", "类目供给增速",
    "类目供需张力", "主营供需分位",
})
CHECKS = {
    "material": ("素材完整性", "商品素材完备", "核对主图、详情和素材规范。"),
    "price": ("价格异常", "参考价格", "核对同类与同规格价格带。"),
    "shop": ("店铺评分", "店铺评分带", "核对评分带及历史样本。"),
    "attributes": ("属性覆盖", "已填属性数量", "核对影响规格与合规的关键属性。"),
    "duplicate": ("重复铺货", None, "对照站内同类刊登的图文和规格，当前回放无可用的重复铺货归因。"),
    "macro": ("市场热度", None, "确认宏观证据的品类、地区及统计口径。"),
    "compliance": ("合规", None, "核对目标市场资质、物流和标签要求。"),
    "return_risk": ("核查退货/评分风险", None, "已核查最强负向风险归因及低销概率尾部，确认品控、退货率与店铺评分风险。"),
    "shop_counterfactual": ("遮蔽店铺历史反事实重算", None, "已模拟遮蔽店铺规模/先验相关最强归因，观察剥离店铺历史后的单品效用边际。"),
    "supply_tension": ("价格带与类目供需张力", None, "已核查价格偏离、类目需求与供给张力，并交叉对照站内外景气方向。"),
    "general": ("一般复核", None, "核对最强反向归因并补足对应资料。"),
}
MATCH = {
    "shop_counterfactual": ("遮蔽店铺", "店铺历史", "反事实", "在售规模", "关注与在售", "店铺占比"),
    "supply_tension": ("供需", "价格带", "类目需求", "类目供给", "价格偏离", "蓝海"),
    "return_risk": ("退货", "低销", "风险", "差评", "质量", "负向归因"),
    "duplicate": ("重复", "同款", "r05"),
    "macro": ("市场", "热度", "宏观", "景气", "风格", "趋势", "地区"),
    "shop": ("店铺", "评分", "信誉"),
    "material": ("素材", "图片", "主图", "r01", "r02"),
    "price": ("价格", "比价", "r06"),
    "attributes": ("属性", "规格"),
    "compliance": ("合规", "资质", "物流", "侵权", "尺码", "r07", "r08", "r09", "r10", "r11"),
}
PRESET_QUESTIONS = (
    {
        "id": "return_risk",
        "label": "核查退货/评分风险",
        "question": "核查退货与评分风险，模拟遮蔽最强负向归因",
    },
    {
        "id": "macro",
        "label": "宏观景气交叉验证",
        "question": "进行宏观景气交叉验证，核对站内外方向张力",
    },
    {
        "id": "shop_counterfactual",
        "label": "遮蔽店铺历史反事实重算",
        "question": "遮蔽店铺历史反事实重算，评估剥离店铺先验后的单品边际",
    },
    {
        "id": "supply_tension",
        "label": "价格带与类目供需张力",
        "question": "核查价格带与类目供需张力及相对价格偏离",
    },
)
LLM_STATUS = {"ok", "offline", "unconfigured", "invalid_configuration", "timeout", "provider_failure"}
MACRO_NUDGE = {"positive": 0.15, "negative": -0.15, "neutral": 0.0}


def decision(margin):
    return "放行" if margin >= 0 else "驳回"


def intent_for(question):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("question")
    if IDENTIFIER.search(question):
        raise ValueError("private_input")
    question = question.lower()
    return next((intent for intent, terms in MATCH.items() if any(term in question for term in terms)), "general")


def resolve_removed_feature(view, intent):
    """Deterministically resolve the masked feature for a follow-up intent."""
    static_target = CHECKS[intent][1]
    if static_target is not None or intent not in {"shop_counterfactual", "supply_tension", "return_risk"}:
        return static_target
    attrs = view["model"]["attributions"]
    if intent == "shop_counterfactual":
        matches = [a for a in attrs if a["feature"] in SHOP_HISTORY_FEATURES]
        return max(matches, key=lambda a: (abs(a["margin_delta"]), a["feature"]))["feature"] if matches else None
    if intent == "supply_tension":
        matches = [a for a in attrs if a["feature"] in PRICE_SUPPLY_FEATURES]
        return max(matches, key=lambda a: (abs(a["margin_delta"]), a["feature"]))["feature"] if matches else None
    negatives = [a for a in attrs if a["margin_delta"] < 0]
    if not negatives:
        return None
    return min(negatives, key=lambda a: (a["margin_delta"], a["feature"]))["feature"]


def compare(view, evidence=None, removed=None):
    raw = view["model"]["decision_margin"]
    adjustment = next((a["margin_delta"] for a in view["model"]["attributions"] if a["feature"] == removed), None)
    a = raw if adjustment is None else raw - adjustment
    nudge = 0.0 if evidence is None else MACRO_NUDGE.get(evidence["signal_direction"], 0.0)
    b = a + nudge
    return {"base": raw, "removed_feature": removed, "removed_delta": adjustment,
            "a": a, "a_decision": decision(a), "b": b, "b_decision": decision(b), "macro_delta": nudge}


class Conflict(Exception):
    pass


def validate_audit(event):
    required = {"event_type", "session", "run_kind", "case_id", "at", "bundle_sha256"}
    fields = {
        "open": ({"recommendation"}, set()),
        "stance": ({"decision"}, set()),
        "macro": ({"evidence_sha256", "recommendation"}, set()),
        "question": ({"intent", "previous_recommendation", "recommendation", "a", "b",
                      "evidence_sha256", "mode", "llm_status", "llm_check", "tokens"}, set()),
        "review": ({"decision", "reason", "recommendation"}, {"mode", "question_reversed"}),
    }
    kind = event["event_type"]
    req_fields, opt_fields = fields[kind]
    if (not required | req_fields <= set(event) <= required | req_fields | opt_fields
            or not re.fullmatch(r"[a-f0-9]{32}", event["session"])
            or event["run_kind"] not in RUNS or event["case_id"] not in IDS
            or not is_timestamp(event["at"]) or not HEX.fullmatch(event["bundle_sha256"])):
        raise ValueError("invalid audit envelope")
    for key in ("decision", "previous_recommendation", "recommendation"):
        if key in event and event[key] not in DECISIONS:
            raise ValueError("invalid decision")
    if kind == "question":
        if (event["intent"] not in CHECKS or event["mode"] not in {LIVE, REPLAY}
                or event["llm_status"] not in LLM_STATUS or
                (event["mode"] == LIVE) != (event["llm_status"] == "ok") or
                (event["mode"] == LIVE and event["llm_check"] not in OPTIONS) or
                (event["mode"] == REPLAY and (event["llm_check"] is not None or event["tokens"] is not None)) or
                (event["tokens"] is not None and (type(event["tokens"]) is not int
                                                 or not 0 <= event["tokens"] <= 1000000)) or
                any(type(event[key]) not in (int, float) or not math.isfinite(event[key]) for key in ("a", "b")) or
                event["recommendation"] != decision(event["b"])):
            raise ValueError("invalid question audit")
    if kind in {"macro", "question"}:
        ref = event["evidence_sha256"]
        if not (kind == "question" and ref is None) and not HEX.fullmatch(ref):
            raise ValueError("invalid evidence link")
    if kind == "review":
        if event["reason"] not in REASONS:
            raise ValueError("invalid review reason")
        if "mode" in event and event["mode"] not in CAPTURE_MODES:
            raise ValueError("invalid capture mode")
        if "question_reversed" in event and type(event["question_reversed"]) is not bool:
            raise ValueError("invalid question_reversed flag")


class ReviewSession:
    def __init__(self, cases, audit, evidence, run_kind, offline):
        self.cases = cases
        self.audit = audit
        self.evidence = evidence
        self.run_kind = run_kind
        self.offline = offline
        self.identity = secrets.token_hex(16)
        self.lock = threading.Lock()
        self.cases_open = {}

    def log(self, case_id, kind, **details):
        return self.audit.append(dict(event_type=kind, case_id=case_id, at=utcnow(),
                                      session=self.identity, run_kind=self.run_kind,
                                      bundle_sha256=self.cases.bundle_sha256, **details))

    def view(self, case_id):
        state = self.cases_open[case_id]
        view = self.cases.blind(case_id)
        evidence = state["evidence"]
        public_evidence = {k: v for k, v in evidence.items() if k != "robots_body"} if evidence else None
        result = {
            **view,
            "comparison": state["comparison"],
            "initial_recommendation": state["initial_recommendation"],
            "evidence": public_evidence,
            "evidence_sha256": state["evidence_sha256"],
            "questions": state["questions"],
            "live_questions": state["live_questions"],
            "stance": state["stance"],
            "review": state["review"],
        }
        if state["review"] is not None:
            result["revealed"] = self.cases.reveal(case_id)
        return result

    def open(self, case_id):
        if case_id not in IDS:
            raise ValueError("case")
        if case_id not in self.cases_open:
            comparison = compare(self.cases.blind(case_id))
            self.log(case_id, "open", recommendation=comparison["b_decision"])
            self.cases_open[case_id] = dict(
                comparison=comparison,
                initial_recommendation=comparison["b_decision"],
                evidence=None,
                evidence_sha256=None,
                questions=[],
                live_questions=0,
                stance=None,
                review=None,
            )
        return self.view(case_id)

    def _capture_mode(self, state):
        if self.run_kind == "mechanism_replay_40":
            return "mechanism_replay_40"
        if self.run_kind == "h2_auto_blind":
            return "h2_auto_blind"
        if self.run_kind == "buyer" and not self.offline and state["live_questions"] > 0:
            return "live_human_api"
        return "offline_replay"

    def apply(self, kind, case_id, payload):
        with self.lock:
            if kind == "open":
                return self.open(case_id)
            if case_id not in self.cases_open:
                raise Conflict("open_required")
            state = self.cases_open[case_id]
            if kind == "original":
                if state["review"] is None:
                    raise Conflict("blind_review")
                try:
                    return {"original": self.cases.original(case_id)}
                except LookupError:
                    raise Conflict("official_data_not_mounted") from None
            if state["review"] is not None:
                raise Conflict("review_already_recorded")
            view = self.cases.blind(case_id)
            category = view["profile"]["category_group"]
            if kind == "stance":
                choice = payload["decision"]
                if choice not in DECISIONS or state["stance"] is not None or state["questions"]:
                    raise Conflict("invalid_stance")
                self.log(case_id, kind, decision=choice)
                state["stance"] = choice
            elif kind == "macro":
                query = validate_query(payload.get("query", query_for(category)))
                if query["main_cate"] != category:
                    raise ValueError("macro query rejected")
                evidence = collect(query, offline=self.offline)
                ref = self.evidence.append(evidence)
                cmp = compare(view, evidence, state["comparison"]["removed_feature"])
                self.log(case_id, kind, evidence_sha256=ref, recommendation=cmp["b_decision"])
                state.update(evidence=evidence, evidence_sha256=ref, comparison=cmp)
            elif kind == "question":
                intent = intent_for(payload["question"])
                title, _, guidance = CHECKS[intent]
                removed = resolve_removed_feature(view, intent)
                cmp = compare(view, state["evidence"], removed)
                query = state["evidence"]["query"] if state["evidence"] else query_for(category)
                llm = assist(query, payload.get("config", {}), offline=self.offline)
                previous = state["comparison"]["b_decision"]
                ref = self.log(case_id, kind, intent=intent, previous_recommendation=previous,
                               recommendation=cmp["b_decision"], a=cmp["a"], b=cmp["b"],
                               evidence_sha256=state["evidence_sha256"], mode=llm["mode"],
                               llm_status=llm["status"], llm_check=llm["check"], tokens=llm["tokens"])
                if llm["status"] == "ok":
                    state["live_questions"] += 1
                state["comparison"] = cmp
                state["questions"].append(dict(at=utcnow(), topic=title, guidance=guidance, comparison=cmp,
                                               previous=previous, mode=llm["mode"], status=llm["status"],
                                               llm_guidance=OPTIONS.get(llm["check"]), sha256=ref))
            elif kind == "review":
                choice, reason = payload["decision"], payload["reason"]
                if choice not in DECISIONS or reason not in REASONS:
                    raise ValueError("invalid review")
                question_reversed = payload.get("question_reversed", False)
                if type(question_reversed) is not bool:
                    raise ValueError("invalid question_reversed")
                if question_reversed:
                    has_flip = (
                        (state["stance"] is not None and state["stance"] != choice)
                        or state["initial_recommendation"] != choice
                    )
                    if not state["questions"] or not has_flip:
                        raise ValueError("invalid question_reversed")
                recommendation = state["comparison"]["b_decision"]
                capture_mode = self._capture_mode(state)
                ref = self.log(case_id, kind, decision=choice, reason=reason,
                               recommendation=recommendation, mode=capture_mode,
                               question_reversed=question_reversed)
                state["review"] = dict(
                    decision=choice,
                    reason=reason,
                    recommendation=recommendation,
                    mode=capture_mode,
                    question_reversed=question_reversed,
                    sha256=ref,
                )
            else:
                raise ValueError("operation")
            return self.view(case_id)
