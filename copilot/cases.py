"""Read private or public desensitized replay data with a narrow blind-view schema."""

import csv
import json
import math
import re
from pathlib import Path

from .ledger import HEX, digest, is_timestamp
from .macro import ENUMS, SOURCES, validate_query
from .priority import build_priority_queue, validate_priority_entry


IDS = tuple(f"CASE-{i:03d}" for i in range(1, 41))
PUBLIC_DATA = Path(__file__).resolve().parent / "data"
BUNDLE_METADATA = {
    "replay_bundle_v0.json": ("v0", "replay"),
    "replay_bundle_f3_provisional.json": ("v1", "candidate"),
    "replay_bundle_v1.json": ("v1", "final"),
    "replay_bundle.json": ("v1", "final"),
}
BUNDLES = tuple(BUNDLE_METADATA)
DEFAULT_BUNDLE = "replay_bundle.json"
TIERS = ("S", "A", "B", "C", "D")
GAINS = (15, 7, 3, 1, 0)
ALLOW_COST = (0, 0, 2, 3, 4)
REJECT_COST = (12, 8, 2, 0, 0)
FEATURES = (
    "合作模式", "店铺主营品类", "商家层级", "供应商层级", "站内比价可用", "参考价格", "已填属性数量",
    "已填属性种类", "商品素材完备", "店铺评分带", "在售规模带", "关注规模带", "老店标记", "时尚店标记", "中价店标记",
)
REASONS = dict(zip((f"R{i:02d}" for i in range(1, 13)), (
    "素材完整性", "图片规格", "类目错挂", "标题违规词", "重复铺货", "价格异常",
    "资质缺失", "IP 风险", "尺码表缺失", "物流属性", "合规文案", "其他",
)))
PROFILE = {
    "category_group": ENUMS["main_cate"],
    "fulfillment_mode": ("全托管", "半托管", "自运营", "未知"),
    "price_band": ("无参考价", "低于10", "10至25", "25至60", "60及以上"),
    "attribute_coverage": ("缺失", "0至5项", "6至12项", "13项及以上"),
    "assets_complete": (True, False),
    "shop_prior_status": ("此前有训练记录", "此前无训练记录"),
}
FIT_WINDOWS = {"held_out_same_batch_replay": "B01 同批留出回放",
               "strictly_prior_batch": "仅使用此前批次"}
ATTRIBUTION_METHOD = "observed_margin_minus_margin_with_one_feature_missing"
NATIVE_METHOD = "mean_fold_lgb_native_logit_contribution_ranked_by_l1"
LABEL_PATTERN = re.compile(r"[\u4e00-\u9fffA-Z0-9]{2,40}\Z")
MACRO_SNAPSHOT_KEYS = frozenset({
    "source_url", "robots_url", "robots_ok", "robots_sha256",
    "robots_http_status", "source_http_status", "event_time", "fetched_at",
    "excerpt", "content_sha256", "excerpt_sha256", "signal_direction",
    "scope", "query", "failure",
})


def utility(probabilities):
    return {
        "allow_u": -sum(probabilities[tier] * cost for tier, cost in zip(TIERS, ALLOW_COST)),
        "reject_u": -sum(probabilities[tier] * cost for tier, cost in zip(TIERS, REJECT_COST)),
        "expected_gain": sum(probabilities[tier] * gain for tier, gain in zip(TIERS, GAINS)),
    }


def validate_model(model, allowed_features):
    keys = {"version", "fit_window", "probability_kind", "probabilities",
            "decision_margin", "attribution_method", "attributions"}
    if set(model) != keys or model["fit_window"] not in FIT_WINDOWS:
        raise ValueError
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model["version"]):
        raise ValueError
    if model["probability_kind"] not in {"uncalibrated_v0_model_probability",
                                        "uncalibrated_model_probability", "calibrated_model_probability"}:
        raise ValueError
    probs = model["probabilities"]
    if (set(probs) != set(TIERS) or any(type(p) not in (int, float) or not 0 <= p <= 1 for p in probs.values())
            or not math.isclose(sum(probs.values()), 1, abs_tol=1e-6)):
        raise ValueError
    u = utility(probs)
    margin = model["decision_margin"]
    if type(margin) not in (int, float) or not math.isclose(margin, u["allow_u"] - u["reject_u"], abs_tol=1e-6):
        raise ValueError
    attrs = model["attributions"]
    if model["attribution_method"] != ATTRIBUTION_METHOD or not isinstance(attrs, list) or len(attrs) > 5:
        raise ValueError
    seen = set()
    for attr in attrs:
        if (set(attr) != {"feature", "margin_delta"} or attr["feature"] not in allowed_features
                or attr["feature"] in seen or type(attr["margin_delta"]) not in (int, float)
                or not math.isfinite(attr["margin_delta"]) or abs(attr["margin_delta"]) > 16):
            raise ValueError
        seen.add(attr["feature"])


def validate_native_attrs(attrs, expected_labels, features):
    if not isinstance(attrs, list) or not 0 <= len(attrs) <= 5:
        raise ValueError
    labels = [attr["feature"] for attr in attrs]
    if labels != expected_labels or not set(labels) <= features:
        raise ValueError
    for attr in attrs:
        tier_values = attr["pred_contrib_logit_by_tier"]
        if (set(attr) != {"feature", "pred_contrib_logit_by_tier"} or set(tier_values) != set(TIERS)
                or any(type(value) not in (float, int) or not math.isfinite(value)
                       for value in tier_values.values())):
            raise ValueError


def validate_macro_snapshot(snapshot):
    if not isinstance(snapshot, dict) or set(snapshot) != MACRO_SNAPSHOT_KEYS:
        raise ValueError
    validate_query(snapshot["query"])
    if snapshot["source_url"] not in SOURCES.values() or not is_timestamp(snapshot["fetched_at"]):
        raise ValueError
    if snapshot["failure"] is None:
        if (snapshot["robots_ok"] is not True or snapshot["signal_direction"] not in {"positive", "negative", "neutral"}
                or not isinstance(snapshot["excerpt"], str) or not HEX.fullmatch(snapshot["content_sha256"])):
            raise ValueError


def resolve_bundle_path(data_dir, bundle):
    if bundle not in BUNDLE_METADATA:
        raise ValueError("unsupported replay bundle")
    data_path = Path(data_dir) if data_dir is not None else None
    candidates = []
    if bundle == "replay_bundle.json":
        candidates.append(PUBLIC_DATA / "replay_bundle.json")
        if data_path is not None:
            candidates.append(data_path / "copilot" / "replay_bundle.json")
            candidates.append(data_path / "copilot" / "replay_bundle_v1.json")
    else:
        if data_path is not None:
            candidates.append(data_path / "copilot" / bundle)
        if bundle == "replay_bundle_v1.json":
            candidates.append(PUBLIC_DATA / "replay_bundle.json")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"replay bundle not found: {bundle}")


class Cases:
    def __init__(self, data_dir=None, bundle=DEFAULT_BUNDLE, *, load_history=True):
        if bundle not in BUNDLE_METADATA:
            raise ValueError("unsupported replay bundle")
        expected_version, self.stage = BUNDLE_METADATA[bundle]
        self.bundle_name = bundle
        self.data_dir = Path(data_dir) if data_dir is not None else None
        official_dir = (self.data_dir / "raw" / "official") if self.data_dir is not None else None
        self.has_official_data = bool(
            official_dir is not None
            and (official_dir / "train.csv").exists()
            and (official_dir / "human_review_sample.csv").exists()
        )
        self.official = official_dir if self.has_official_data else None
        bundle_path = resolve_bundle_path(self.data_dir, bundle)
        self.bundle_path = bundle_path
        raw = bundle_path.read_bytes()
        self.bundle_sha256 = digest(raw)
        packet = json.loads(raw)
        self.version = packet["schema_version"]
        required_top = {"schema_version", "case_count", "cases"}
        optional_top = {"macro_snapshots", "priority_queue"} if self.stage == "final" else set()
        if (self.version != expected_version
                or not required_top <= set(packet) <= required_top | optional_top
                or packet["case_count"] != len(IDS)):
            raise ValueError("unsupported replay bundle")
        self.all = {}
        self.native = {}
        self.macro_snapshots = {}
        self.case_macro = {}
        self.priority_by_id = {}
        try:
            features = set(FEATURES) if self.version == "v0" else self._load_labels(bundle_path.parent)
            if "macro_snapshots" in packet:
                if not isinstance(packet["macro_snapshots"], dict):
                    raise ValueError
                for cate, snap in packet["macro_snapshots"].items():
                    if cate not in ENUMS["main_cate"]:
                        raise ValueError
                    validate_macro_snapshot(snap)
                    self.macro_snapshots[cate] = snap
            required_row = {"case_id", "item_id_sha256_12", "model", "profile"}
            optional_row = {"native_attributions", "macro_snapshot", "priority"} if self.stage == "final" else set()
            for row in packet["cases"]:
                if (not required_row <= set(row) <= required_row | optional_row
                        or row["case_id"] in self.all
                        or not re.fullmatch(r"[0-9a-f]{12}", row["item_id_sha256_12"])):
                    raise ValueError
                validate_model(row["model"], features)
                profile = row["profile"]
                if (set(profile) != set(PROFILE)
                        or type(profile["assets_complete"]) is not bool
                        or any(profile[key] not in values for key, values in PROFILE.items())):
                    raise ValueError
                case_id = row["case_id"]
                self.all[case_id] = {k: row[k] for k in ("case_id", "item_id_sha256_12", "model", "profile")}
                if "native_attributions" in row:
                    expected_labels = [attr["feature"] for attr in row["model"]["attributions"]]
                    validate_native_attrs(row["native_attributions"], expected_labels, features)
                    self.native[case_id] = row["native_attributions"]
                if "macro_snapshot" in row:
                    validate_macro_snapshot(row["macro_snapshot"])
                    self.case_macro[case_id] = row["macro_snapshot"]
                    self.macro_snapshots.setdefault(profile["category_group"], row["macro_snapshot"])
                if "priority" in row:
                    validate_priority_entry(row["priority"])
                    self.priority_by_id[case_id] = row["priority"]
            hash_ids = {row["item_id_sha256_12"] for row in self.all.values()}
            if set(self.all) != set(IDS) or len(hash_ids) != len(IDS):
                raise ValueError
            if self.version == "v0" and sum(
                c["model"]["fit_window"] == "held_out_same_batch_replay" for c in self.all.values()
            ) != 10:
                raise ValueError
            native_path = bundle_path.with_name(bundle_path.stem + "_native.json")
            if self.version == "v1" and native_path.exists():
                sidecar_native = self._load_native(native_path, features)
                if self.native and self.native != sidecar_native:
                    raise ValueError
                self.native = sidecar_native
            computed_by_id, computed_summary = build_priority_queue(
                [self.all[case_id] for case_id in IDS],
                self.macro_snapshots,
            )
            if self.priority_by_id:
                if set(self.priority_by_id) != set(IDS):
                    raise ValueError
                self.priority_summary = packet.get("priority_queue", computed_summary)
            else:
                self.priority_by_id = computed_by_id
                self.priority_summary = computed_summary
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError("invalid private replay bundle") from None
        self.history = self._load_history(hash_ids) if (load_history and self.has_official_data) else None

    @staticmethod
    def _load_labels(directory):
        path = directory / "m2_feature_labels_v1.json"
        if not path.exists():
            path = PUBLIC_DATA / "m2_feature_labels_v1.json"
        labels = json.loads(path.read_bytes())
        if (set(labels) != {"schema_version", "attribution_method", "native_selection", "labels"}
                or labels["schema_version"] != "v1" or labels["attribution_method"] != ATTRIBUTION_METHOD
                or labels["native_selection"] != NATIVE_METHOD or not 1 <= len(labels["labels"]) <= 200
                or not all(LABEL_PATTERN.fullmatch(label) for label in labels["labels"])
                or len(set(labels["labels"])) != len(labels["labels"])):
            raise ValueError
        return set(labels["labels"])

    def _load_native(self, path, features):
        packet = json.loads(path.read_bytes())
        if (set(packet) != {"schema_version", "bundle_sha256", "method", "cases"}
                or packet["schema_version"] != "v1-native-pred-contrib"
                or packet["bundle_sha256"] != self.bundle_sha256 or packet["method"] != NATIVE_METHOD):
            raise ValueError
        native = {}
        for row in packet["cases"]:
            case_id, attrs = row["case_id"], row["attributions"]
            if set(row) != {"case_id", "attributions"} or case_id in native:
                raise ValueError
            expected_labels = [attr["feature"] for attr in self.all[case_id]["model"]["attributions"]]
            validate_native_attrs(attrs, expected_labels, features)
            native[case_id] = attrs
        if set(native) != set(IDS):
            raise ValueError
        return native

    def _rows(self, name):
        if self.official is None:
            raise LookupError("official_data_not_mounted")
        with (self.official / name).open(encoding="utf-8-sig", newline="") as file:
            yield from csv.DictReader(file)

    def _load_history(self, wanted):
        history = {}
        for row in self._rows("human_review_sample.csv"):
            item = row["item_id"].strip()
            short = digest(item.encode())[:12]
            if short in wanted:
                if short in history:
                    raise ValueError("duplicate review match")
                history[short] = {"item": item, "machine_verdict": row["machine_verdict"],
                                  "human_verdict": row["human_verdict"], "human_note": row["human_note"]}
        found = {entry["item"]: entry for entry in history.values()}
        for row in self._rows("train.csv"):
            item = row["item_id"].strip()
            if item in found:
                found[item]["tier"] = row["tier"]
        for row in self._rows("baseline_scores.csv"):
            item = row["item_id"].strip()
            if item in found:
                found[item].update(baseline_score=row["score"], top3_reasons=row["top3_reasons"])
        if (set(history) != wanted or any(entry.get("tier") not in TIERS or "baseline_score" not in entry
                                         for entry in history.values())):
            raise ValueError("missing official case matches")
        reasons = {row["code"]: row["name"] for row in self._rows("audit_reason_dict.csv")}
        if reasons != REASONS:
            raise ValueError("invalid official reason dictionary")
        return history

    def queue(self, priority_only=False):
        ordered = sorted(IDS, key=lambda cid: (self.priority_by_id[cid]["priority_rank"], cid))
        if priority_only:
            ordered = [cid for cid in ordered if self.priority_by_id[cid]["in_priority_28"]]
        items = []
        for case_id in ordered:
            row = self.all[case_id]
            pr = self.priority_by_id[case_id]
            items.append({
                "case_id": case_id,
                "category": row["profile"]["category_group"],
                "fulfillment_mode": row["profile"]["fulfillment_mode"],
                "fit_window": FIT_WINDOWS[row["model"]["fit_window"]],
                "decision_margin": row["model"]["decision_margin"],
                "in_priority_28": pr["in_priority_28"],
                "priority_rank": pr["priority_rank"],
                "conflict_level": pr["conflict_level"],
                "direction_role": pr["direction_role"],
                "tension_summary": pr["tension_summary"],
                "tension_signals": pr["tension_signals"],
            })
        return items

    def blind(self, case_id):
        row = self.all[case_id]
        p = row["profile"]
        model = row["model"]
        return {
            "case_id": case_id,
            "profile": p,
            "model": model,
            "utility": utility(model["probabilities"]),
            "native_attributions": self.native.get(case_id),
            "macro_snapshot": self.case_macro.get(case_id) or self.macro_snapshots.get(p["category_group"]),
            "priority": self.priority_by_id.get(case_id),
            "fit_window_label": FIT_WINDOWS[model["fit_window"]],
            "summary": f"{p['category_group']} · {p['fulfillment_mode']} · {p['price_band']} · "
                       f"{'素材完备' if p['assets_complete'] else '素材未完备'}",
        }

    def reveal(self, case_id):
        if self.history is None:
            return {"available": False, "notice": "未挂载本地官方数据目录（--data-dir），仅保存脱敏审计记录。"}
        short = self.all[case_id]["item_id_sha256_12"]
        return {key: value for key, value in self.history[short].items() if key != "item"}

    def original(self, case_id):
        if self.history is None or self.official is None:
            raise LookupError("official_data_not_mounted")
        item = self.history[self.all[case_id]["item_id_sha256_12"]]["item"]
        for row in self._rows("train.csv"):
            if row["item_id"].strip() == item:
                return row
        raise ValueError("missing original case")
