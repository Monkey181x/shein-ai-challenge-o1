"""Strictly pre-review 28-case high-conflict blind priority queue builder."""

from collections import Counter


FORBIDDEN_TRUTH_KEYS = frozenset({
    "tier", "human_verdict", "machine_verdict", "human_note", "baseline_score",
    "top3_reasons", "revealed", "original", "item_id", "attr_vals",
})
DEMAND_CATEGORY_FEATURES = frozenset({
    "最近类目需求", "店铺主营品类", "当批类目供给", "类目供需张力", "类目需求动能",
})
CONFLICT_LEVELS = ("高冲突", "中冲突", "低冲突对照")
DIRECTION_ROLES = ("正向打捞临界款", "反向拦截高危款", "临界双向博弈款", "分层对照款")
PRIORITY_COUNT = 28


def _assert_blind_input(case):
    if FORBIDDEN_TRUTH_KEYS & set(case):
        raise ValueError("priority queue input contains forbidden post-review fields")
    profile = case.get("profile", {})
    model = case.get("model", {})
    if FORBIDDEN_TRUTH_KEYS & set(profile) or FORBIDDEN_TRUTH_KEYS & set(model):
        raise ValueError("priority queue nested input contains forbidden fields")


def _summarize_tension(u, role, macro_excerpt, signals):
    margin_tag = f"ΔU={u:+.3f}"
    parts = [f"{role}({margin_tag})"]
    if signals:
        parts.append(" / ".join(signals[:2]))
    if macro_excerpt:
        parts.append(f"宏观:{macro_excerpt}")
    return "｜".join(parts)


def score_blind_case(case, macro_snapshot=None):
    """Score one case strictly from pre-review visible signals."""
    _assert_blind_input(case)
    profile = case["profile"]
    model = case["model"]
    u = float(model["decision_margin"])
    probs = model["probabilities"]
    p_cd = float(probs["C"]) + float(probs["D"])
    attrs = model["attributions"]
    pos_sum = sum(float(a["margin_delta"]) for a in attrs if a["margin_delta"] > 0)
    neg_sum = sum(float(a["margin_delta"]) for a in attrs if a["margin_delta"] < 0)
    abs_neg = abs(neg_sum)
    demand_neg = sum(
        float(a["margin_delta"]) for a in attrs
        if a["feature"] in DEMAND_CATEGORY_FEATURES and a["margin_delta"] < 0
    )

    macro = macro_snapshot or {}
    macro_dir = macro.get("signal_direction")
    macro_excerpt = macro.get("excerpt") if not macro.get("failure") else None

    assets_incomplete = profile.get("assets_complete") is False
    attr_missing = profile.get("attribute_coverage") == "缺失"
    cold_shop = profile.get("shop_prior_status") == "此前无训练记录"
    no_price = profile.get("price_band") == "无参考价"
    non_full = profile.get("fulfillment_mode") not in {"全托管", "未知"}

    signals = []
    if u < 0 and macro_dir == "positive":
        signals.append("内源驳回×宏观正向")
    elif u >= 0 and macro_dir == "negative":
        signals.append("内源看涨×宏观负向")
    if u >= 0 and (assets_incomplete or attr_missing):
        signals.append("内源看涨×素材/属性缺失")
    if u >= 0 and abs_neg >= 0.35:
        signals.append("看涨模型×强负向归因")
    if u >= 0 and macro_dir == "positive" and demand_neg <= -0.20:
        signals.append("类目负归因×宏观扩张")
    if abs(u) <= 0.65:
        signals.append("临界决策边际")
    if u >= 0 and p_cd >= 0.35:
        signals.append("高C/D低销尾部风险")
    if u < 0 and pos_sum >= 0.15:
        signals.append("驳回内含强正向因子")
    if macro_dir is None:
        signals.append("宏观白名单未覆盖")
    if cold_shop and non_full:
        signals.append("冷店非全托管")
    elif cold_shop:
        signals.append("冷店无前序训练记录")

    is_high_conflict = (
        (u < 0 and macro_dir == "positive")
        or (u >= 0 and macro_dir == "negative")
        or (u >= 0 and (assets_incomplete or attr_missing))
        or (u >= 0 and abs_neg >= 0.35)
        or (u >= 0 and abs(u) <= 0.90 and p_cd >= 0.35 and abs_neg >= 0.20)
        or (u >= 0 and macro_dir == "positive" and demand_neg <= -0.20 and p_cd >= 0.35)
    )
    is_mid_conflict = (not is_high_conflict) and (
        abs(u) <= 0.65 or abs_neg >= 0.15 or p_cd >= 0.30 or macro_dir is None or cold_shop
    )
    conflict_level = "高冲突" if is_high_conflict else ("中冲突" if is_mid_conflict else "低冲突对照")

    if u < 0:
        direction_role = "正向打捞临界款"
    elif 0 <= u <= 0.65:
        direction_role = "临界双向博弈款"
    elif assets_incomplete or attr_missing or abs_neg >= 0.25 or p_cd >= 0.33 or macro_dir is None:
        direction_role = "反向拦截高危款"
    else:
        direction_role = "分层对照款"

    score = 0.0
    if u < 0 and macro_dir == "positive":
        score += 3.0 + max(0.0, 2.0 - abs(u)) * 0.7 + min(pos_sum, 1.0) * 0.8
    elif u < 0:
        score += 2.2 + max(0.0, 2.0 - abs(u)) * 0.6 + min(pos_sum, 1.0) * 0.6
    if u >= 0 and (assets_incomplete or attr_missing):
        score += 3.6 + (0.4 if non_full else 0.0) + (0.3 if cold_shop else 0.0)
    if u >= 0:
        score += min(abs_neg, 1.2) * 2.4
        score += max(0.0, 1.0 - min(u, 1.0)) * 1.4
        if p_cd >= 0.35:
            score += (p_cd - 0.30) * 4.0
        if macro_dir == "positive" and demand_neg <= -0.20:
            score += abs(demand_neg) * 1.2
    if macro_dir is None:
        score += 1.4
    if cold_shop:
        score += 0.35
    if no_price:
        score += 0.20

    return {
        "case_id": case["case_id"],
        "category": profile["category_group"],
        "fulfillment_mode": profile["fulfillment_mode"],
        "conflict_level": conflict_level,
        "direction_role": direction_role,
        "tension_score": round(score, 4),
        "tension_signals": signals or ["常规对照样本"],
        "tension_summary": _summarize_tension(u, direction_role, macro_excerpt, signals),
    }


def build_priority_queue(cases, macro_snapshots=None, target_count=PRIORITY_COUNT):
    """Build deterministic stratified 28-case priority metadata from blind cases only."""
    macro_snapshots = macro_snapshots or {}
    scored = [
        score_blind_case(case, macro_snapshots.get(case.get("profile", {}).get("category_group")))
        for case in cases
    ]
    ranked = sorted(scored, key=lambda item: (-item["tension_score"], item["case_id"]))
    limit = min(target_count, len(ranked))
    selected = list(ranked[:limit])

    # Ensure every observed category has at least one representative in the priority queue.
    selected_cates = {item["category"] for item in selected}
    all_cates = {item["category"] for item in scored}
    for missing_cate in sorted(all_cates - selected_cates):
        candidate = next((item for item in ranked[limit:] if item["category"] == missing_cate), None)
        if candidate is None:
            continue
        cate_counts = Counter(item["category"] for item in selected)
        for idx in range(len(selected) - 1, -1, -1):
            if cate_counts[selected[idx]["category"]] > 2 and selected[idx]["conflict_level"] != "高冲突":
                selected[idx] = candidate
                break

    selected_ids = {item["case_id"] for item in selected}
    buckets = {
        role: sorted(
            [item for item in selected if item["direction_role"] == role],
            key=lambda item: (-item["tension_score"], item["case_id"]),
        )
        for role in DIRECTION_ROLES
    }
    pattern = ("正向打捞临界款", "反向拦截高危款", "临界双向博弈款", "反向拦截高危款")
    ordered_priority = []
    while any(buckets.values()):
        progressed = False
        for role in pattern:
            if buckets[role]:
                ordered_priority.append(buckets[role].pop(0))
                progressed = True
        if not progressed:
            for role in ("反向拦截高危款", "临界双向博弈款", "正向打捞临界款", "分层对照款"):
                if buckets[role]:
                    ordered_priority.append(buckets[role].pop(0))
                    break

    remainder = [item for item in ranked if item["case_id"] not in selected_ids]
    by_case = {}
    for rank, item in enumerate(ordered_priority, start=1):
        by_case[item["case_id"]] = {
            "in_priority_28": True,
            "priority_rank": rank,
            "conflict_level": item["conflict_level"],
            "direction_role": item["direction_role"],
            "tension_score": item["tension_score"],
            "tension_signals": list(item["tension_signals"]),
            "tension_summary": item["tension_summary"],
        }
    for offset, item in enumerate(remainder, start=len(ordered_priority) + 1):
        by_case[item["case_id"]] = {
            "in_priority_28": False,
            "priority_rank": offset,
            "conflict_level": item["conflict_level"],
            "direction_role": item["direction_role"],
            "tension_score": item["tension_score"],
            "tension_signals": list(item["tension_signals"]),
            "tension_summary": item["tension_summary"],
        }

    summary = {
        "selection_basis": "strictly_pre_review_signals_only",
        "total_cases": len(cases),
        "priority_count": len(ordered_priority),
        "high_conflict_count": sum(item["conflict_level"] == "高冲突" for item in ordered_priority),
        "conflict_counts": dict(sorted(Counter(item["conflict_level"] for item in ordered_priority).items())),
        "role_counts": dict(sorted(Counter(item["direction_role"] for item in ordered_priority).items())),
        "category_counts": dict(sorted(Counter(item["category"] for item in ordered_priority).items())),
        "fulfillment_counts": dict(sorted(Counter(item["fulfillment_mode"] for item in ordered_priority).items())),
        "ordered_case_ids": [item["case_id"] for item in ordered_priority],
    }
    return by_case, summary


def validate_priority_entry(entry):
    keys = {
        "in_priority_28", "priority_rank", "conflict_level", "direction_role",
        "tension_score", "tension_signals", "tension_summary",
    }
    if (not isinstance(entry, dict) or set(entry) != keys
            or type(entry["in_priority_28"]) is not bool
            or type(entry["priority_rank"]) is not int or not 1 <= entry["priority_rank"] <= 40
            or entry["conflict_level"] not in CONFLICT_LEVELS
            or entry["direction_role"] not in DIRECTION_ROLES
            or type(entry["tension_score"]) not in (int, float)
            or not isinstance(entry["tension_signals"], list)
            or not all(isinstance(tag, str) and 1 <= len(tag) <= 40 for tag in entry["tension_signals"])
            or not isinstance(entry["tension_summary"], str) or not 1 <= len(entry["tension_summary"]) <= 200):
        raise ValueError("invalid priority entry")
