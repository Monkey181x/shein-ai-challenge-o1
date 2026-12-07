"use strict";

const byId = (id) => document.getElementById(id);
const text = (id, value) => { byId(id).textContent = value; };
const show = (id, visible) => { byId(id).hidden = !visible; };
const signed = (value) => `${value >= 0 ? "+" : ""}${value.toFixed(3)}`;
const replayMode = "Deterministic Replay Mode";

const labels = {
  category_group: "品类",
  fulfillment_mode: "合作模式",
  price_band: "价格带",
  attribute_coverage: "已填属性",
  assets_complete: "素材",
  shop_prior_status: "训练窗店铺记录",
};
const failureLabels = {
  offline: "当前服务处于离线模式。",
  outside_coverage: "当前白名单公报未覆盖该查询口径。",
  robots_http: "robots 请求失败。",
  robots_invalid: "robots 内容无法确认。",
  robots_denied: "robots 禁止采集。",
  source_http: "公开页面请求失败。",
  source_invalid: "公开页面缺少可核验的对应统计。",
  timeout: "宏观采集超过 5 秒。",
  unavailable: "直连宏观源暂时不可用。",
};
const llmLabels = {
  offline: "离线模式",
  unconfigured: "本页和环境中缺少完整配置",
  invalid_configuration: "模型配置无效",
  timeout: "模型请求达到 20 秒上限",
  provider_failure: "模型请求或响应校验失败",
};
const modeLabels = {
  live_human_api: "live_human_api（真实买手+在线API）",
  offline_replay: "offline_replay（离线/回放，不计入真人进度）",
  mechanism_replay_40: "mechanism_replay_40（40案机制覆盖，不计入真人进度）",
  h2_auto_blind: "h2_auto_blind（H2自动盲测，不计入真人进度）",
};

const sessionCompleted = new Set();
const liveCompleted = new Set();
const ledgerCompleted = new Set();
const macroAttempted = new Set();

let token;
let queue = [];
let prioritySummary = null;
let presets = [];
let reasons = {};
let view = null;
let config = {};
let busy = false;
let offline = false;
let runKind = "preflight";
let hasOfficialData = true;
let queueTab = "priority";

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value != null) element.textContent = value;
  if (className) element.className = className;
  return element;
}

async function api(action, data = {}) {
  const headers = {"Content-Type": "application/json"};
  if (token) headers["X-Review-Session"] = token;
  const response = await fetch("/api/" + action, {
    method: "POST",
    headers,
    body: JSON.stringify(data),
    cache: "no-store",
    credentials: "omit",
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function mode(label, status) {
  const item = byId("mode");
  item.textContent = label;
  item.classList.toggle("live", label !== replayMode);
  item.title = llmLabels[status] || "";
}

function setNotice(message) {
  text("notice", message);
  show("notice", Boolean(message));
}

async function operation(task, fallback = "本地操作未完成，请重试。") {
  if (busy) return;
  busy = true;
  setNotice("");
  byId("workspace").setAttribute("aria-busy", "true");
  try {
    await task();
  } catch (error) {
    setNotice(error.message === "session_required" ? "本页审核会话已过期，请刷新页面重新建立本地会话。" : fallback);
  } finally {
    busy = false;
    byId("workspace").setAttribute("aria-busy", "false");
  }
}

function updateDualCounters(progress) {
  if (!progress) return;
  liveCompleted.clear();
  ledgerCompleted.clear();
  for (const id of progress.live_completed_case_ids || []) liveCompleted.add(id);
  for (const id of progress.all_completed_case_ids || []) ledgerCompleted.add(id);

  const liveCount = progress.live_human_api_interactions || 0;
  const liveTarget = progress.live_target || 25;
  const revCount = progress.question_reversal_closures || 0;
  const revTarget = progress.reversal_target || 7;
  const salvage = progress.salvage_reversals || 0;
  const intercept = progress.intercept_reversals || 0;

  text("live-counter", `${liveCount} / ${liveTarget}`);
  byId("live-progress").max = liveTarget;
  byId("live-progress").value = Math.min(liveCount, liveTarget);
  byId("live-counter-box").classList.toggle("met", liveCount >= liveTarget);

  text("reversal-counter", `${revCount} / ${revTarget}`);
  byId("reversal-progress").max = revTarget;
  byId("reversal-progress").value = Math.min(revCount, revTarget);
  byId("reversal-counter-box").classList.toggle("met", revCount >= revTarget && salvage > 0 && intercept > 0);
  text("reversal-breakdown", `正向打捞（驳回→放行）${salvage} · 反向拦截（放行→驳回）${intercept}`);

  const modes = progress.completed_by_mode || {};
  const otherTotal = (modes.offline_replay || 0) + (modes.mechanism_replay_40 || 0) + (modes.h2_auto_blind || 0);
  text(
    "live-counter-note",
    otherTotal > 0
      ? `已隔离非真人记录 ${otherTotal} 案（不混入 live_human_api 计数）`
      : "仅统计当前日志目录中真实在线 API 交互"
  );
}

function isCaseDone(caseId) {
  if (runKind === "buyer" && !offline) {
    return liveCompleted.has(caseId) || sessionCompleted.has(caseId);
  }
  return ledgerCompleted.has(caseId) || sessionCompleted.has(caseId);
}

function visibleQueueRows() {
  const base = queueTab === "priority" ? queue.filter((row) => row.in_priority_28) : queue;
  const query = byId("filter").value.toLowerCase().trim();
  if (!query) return base;
  return base.filter((row) => [
    row.case_id, row.category, row.fulfillment_mode, row.conflict_level, row.direction_role,
  ].join(" ").toLowerCase().includes(query));
}

function conflictClass(level) {
  return level === "高冲突" ? "high" : level === "中冲突" ? "mid" : "low";
}

function showQueue() {
  const priorityRows = queue.filter((row) => row.in_priority_28);
  const doneInPriority = priorityRows.filter((row) => isCaseDone(row.case_id)).length;
  const doneInAll = queue.filter((row) => isCaseDone(row.case_id)).length;
  byId("tab-priority").textContent = `优先队列 (${priorityRows.length})`;
  byId("tab-all").textContent = `全量案例 (${queue.length})`;
  byId("tab-priority").classList.toggle("active", queueTab === "priority");
  byId("tab-all").classList.toggle("active", queueTab === "all");
  byId("tab-priority").setAttribute("aria-selected", String(queueTab === "priority"));
  byId("tab-all").setAttribute("aria-selected", String(queueTab === "all"));

  text("progress", `优先队列 ${doneInPriority} / ${priorityRows.length} 已审 · 全量 ${doneInAll} / ${queue.length}`);
  if (prioritySummary) {
    const roles = prioritySummary.role_counts || {};
    text(
      "queue-summary",
      `审前分层：高冲突 ${prioritySummary.high_conflict_count || 0}｜打捞 ${roles["正向打捞临界款"] || 0} · 拦截 ${roles["反向拦截高危款"] || 0} · 临界 ${roles["临界双向博弈款"] || 0}`
    );
  }

  const rows = visibleQueueRows();
  byId("cases").replaceChildren(...rows.map((row) => {
    const isLive = liveCompleted.has(row.case_id);
    const isDone = isCaseDone(row.case_id);
    const button = node(
      "button",
      null,
      `case-button${isLive ? " done-live" : isDone ? " done-other" : ""}`
    );
    button.type = "button";
    button.setAttribute("aria-current", String(view?.case_id === row.case_id));

    const top = node("div", null, "case-button-top");
    const rankPrefix = row.priority_rank ? `#${String(row.priority_rank).padStart(2, "0")} ` : "";
    top.append(
      node("strong", `${rankPrefix}${row.case_id}`),
      node("span", row.conflict_level || "", `mini-tag ${conflictClass(row.conflict_level)}`)
    );

    const sub = node("div", null, "case-button-sub");
    const roleShort = (row.direction_role || "").replace("临界款", "").replace("高危款", "").replace("博弈款", "");
    const statusText = isLive ? "live已审" : isDone ? "已审" : "待审";
    const statusTag = node("span", statusText, isLive ? "mini-tag status-live" : isDone ? "mini-tag status-other" : "");
    sub.append(node("span", `${row.category} · ${roleShort || row.fulfillment_mode}`), statusTag);

    button.append(top, sub);
    button.addEventListener("click", () => operation(() => openCase(row.case_id)));
    return button;
  }));
}

function nextUnreviewedId(excludeId = null) {
  const priorityFirst = [...queue.filter((r) => r.in_priority_28), ...queue.filter((r) => !r.in_priority_28)];
  const next = priorityFirst.find((row) => row.case_id !== excludeId && !isCaseDone(row.case_id));
  return next ? next.case_id : null;
}

function showProfile() {
  byId("profile").replaceChildren(...Object.entries(labels).flatMap(([field, label]) => {
    const value = view.profile[field];
    return [node("dt", label), node("dd", typeof value === "boolean" ? (value ? "完备" : "未完备") : value)];
  }));
  byId("probabilities").replaceChildren(...["S", "A", "B", "C", "D"].map((tier) => {
    const value = view.model.probabilities[tier];
    const row = node("div", null, "prob-row");
    const meter = node("meter");
    meter.min = 0;
    meter.max = 1;
    meter.value = value;
    meter.setAttribute("aria-label", `${tier} 档概率`);
    row.append(node("strong", tier), meter, node("span", `${(100 * value).toFixed(1)}%`));
    return row;
  }));
  const u = view.utility;
  byId("utility").replaceChildren(
    node("span", `放行 U ${u.allow_u.toFixed(3)}`),
    node("span", `驳回 U ${u.reject_u.toFixed(3)}`),
    node("span", `原始 ΔU ${signed(view.model.decision_margin)}`),
    node("span", `预期收益 ${u.expected_gain.toFixed(3)}`)
  );
  const kind = view.model.probability_kind.startsWith("uncalibrated") ? "未校准概率" : "已校准概率";
  text("model-note", `${view.model.version} · ${kind}`);

  const attr = view.model.attributions.map((value) => {
    const row = node("li");
    row.append(
      node("span", value.feature),
      node("strong", signed(value.margin_delta), value.margin_delta >= 0 ? "allow" : "reject")
    );
    return row;
  });
  byId("attributions").replaceChildren(...(attr.length ? attr : [node("li", "本案无可显示的遮蔽归因")]));

  const native = view.native_attributions || [];
  show("native", Boolean(native.length));
  byId("native-list").replaceChildren(...native.map((value) => {
    const row = node("li");
    const tiers = ["S", "A", "B", "C", "D"].map((tier) => `${tier} ${signed(value.pred_contrib_logit_by_tier[tier])}`);
    row.append(node("strong", value.feature), node("span", tiers.join(" · ")));
    return row;
  }));
}

function showCounter() {
  const cmp = view.comparison;
  text("recommendation", cmp.b_decision);
  byId("recommendation").className = cmp.b_decision === "放行" ? "allow" : "reject";
  text("a", `${cmp.a_decision}  ${signed(cmp.a)}`);
  text("b", `${cmp.b_decision}  ${signed(cmp.b)}`);
  text("nudge", signed(cmp.macro_delta));
  const removed = cmp.removed_feature;
  const note = !removed ? "" : cmp.removed_delta === null ? `${removed}无可用遮蔽归因。 ` : `已模拟遮蔽「${removed}」（原贡献 ${signed(cmp.removed_delta)}）。 `;
  text("counter-note", note + "宏观方向增量固定 ±0.150 效用单位，以效用差 0 为阈值，概率保持冻结模型原值。");

  const snap = view.macro_snapshot;
  if (snap && !snap.failure) {
    text("macro-baseline", `回放包基线宏观快照：${snap.excerpt}（统计期 ${snap.event_time} · robots 允许 · sha256 ${snap.content_sha256.slice(0, 12)}）`);
    show("macro-baseline", true);
  } else if (snap && snap.failure) {
    text("macro-baseline", `回放包基线宏观快照：${failureLabels[snap.failure] || snap.failure}`);
    show("macro-baseline", true);
  } else {
    show("macro-baseline", false);
  }

  const e = view.evidence;
  if (!e) {
    text("evidence", "等待本次会话查询公开品类汇总。");
    show("source", false);
    text("evidence-meta", "");
    return;
  }
  byId("region").value = e.query.region;
  if (e.failure) {
    text("evidence", `${failureLabels[e.failure] || "宏观证据不可用。"} B 使用本地 A 的结果。`);
  } else {
    text("evidence", `${e.excerpt}。 ${e.scope}`);
    byId("source").href = e.source_url;
  }
  show("source", !e.failure);
  const facts = [
    e.event_time ? `统计期截至 ${e.event_time}` : "",
    `采集 ${e.fetched_at}`,
    `robots ${e.robots_ok === true ? "允许" : e.robots_ok === false ? "拒绝" : "未确认"}`,
    e.content_sha256 ? `原文 ${e.content_sha256.slice(0, 12)}` : "",
    `证据 ${view.evidence_sha256.slice(0, 12)}`,
  ].filter(Boolean);
  text("evidence-meta", facts.join(" · "));
}

function showQuestions() {
  const locked = Boolean(view.review);
  show("stance-panel", !view.stance && !view.questions.length && !locked);
  show("stance-reminder", !view.stance && !locked);
  show("question-form", !locked);
  show("preset-buttons", !locked);
  text(
    "stance-state",
    view.stance
      ? `已锁定追问前初判：${view.stance}`
      : view.questions.length ? "本案未记录追问前初判（已直接进入追问）。" : ""
  );

  const last = view.questions.at(-1);
  mode(last?.mode || replayMode, last?.status || (offline ? "offline" : ""));

  byId("questions").replaceChildren(...view.questions.map((q) => {
    const el = node("article", null, "question-card");
    const maskedInfo = q.comparison.removed_feature
      ? `（模拟遮蔽：${q.comparison.removed_feature} ${q.comparison.removed_delta != null ? signed(q.comparison.removed_delta) : "无匹配"}）`
      : "";
    el.append(
      node("strong", `${q.topic}${maskedInfo}`),
      node("p", q.guidance),
      node("p", `模型建议 ${q.previous} → ${q.comparison.b_decision} · A ${signed(q.comparison.a)} / B ${signed(q.comparison.b)}`)
    );
    if (q.llm_guidance) el.append(node("p", `模型核查清单：${q.llm_guidance}`));
    el.append(node("p", [q.mode, llmLabels[q.status], `审计 ${q.sha256.slice(0, 12)}`].filter(Boolean).join(" · "), "muted"));
    return el;
  }));
}

function syncDecisionUI(choice) {
  byId("decision").value = choice;
  byId("decision-allow").classList.toggle("active-allow", choice === "放行");
  byId("decision-reject").classList.toggle("active-reject", choice === "驳回");
  syncReversalBox(true);
}

function syncReasonUI(code) {
  byId("reason").value = code;
  text("reason-selected", code && reasons[code] ? `已选：${code} · ${reasons[code]}` : "未选择");
  for (const chip of byId("reason-chips").children) {
    chip.classList.toggle("selected", chip.dataset.code === code);
  }
}

function syncReversalBox(autoSuggest = false) {
  const checkbox = byId("question-reversed");
  const box = byId("reversal-box");
  if (!view || view.review) return;
  const choice = byId("decision").value;
  const hasQuestion = view.questions.length > 0;
  const stanceFlip = Boolean(view.stance && choice && choice !== view.stance);
  const recFlip = Boolean(view.initial_recommendation && choice && choice !== view.initial_recommendation);
  const eligible = hasQuestion && (stanceFlip || recFlip);

  checkbox.disabled = !eligible;
  if (!eligible) {
    checkbox.checked = false;
    box.classList.remove("highlight");
    text(
      "reversal-hint",
      !hasQuestion
        ? "请先在步骤 2 完成至少 1 次追问，方可确认基于追问改判。"
        : !choice
          ? "请先选择最终裁决（放行 / 驳回）。"
          : "当前最终裁决与初判及初始建议一致，未发生方向推翻。"
    );
    return;
  }

  const from = stanceFlip ? view.stance : view.initial_recommendation;
  const dirLabel = `${from}→${choice}` === "驳回→放行" ? "正向打捞（驳回→放行）" : "反向拦截（放行→驳回）";
  if (autoSuggest && stanceFlip) {
    checkbox.checked = true;
  }
  box.classList.add("highlight");
  text(
    "reversal-hint",
    `检测到方向推翻：${dirLabel}${stanceFlip ? "（相对步骤 1 初判）" : "（相对模型初始建议）"}。勾选后计入追问推翻闭环。`
  );
}

function showReview() {
  text("review-state", view.review ? "已提交并揭晓" : "审前盲态");
  show("review-form", !view.review);
  show("reveal", Boolean(view.revealed));
  show("post-review-actions", Boolean(view.review));
  show("original-toggle", Boolean(view.review && hasOfficialData));
  byId("macro-button").disabled = Boolean(view.review);
  byId("region").disabled = Boolean(view.review);
  syncReversalBox(false);

  if (!view.review) return;
  const h = view.revealed || {};
  const parts = [
    node("p", `本次最终裁决：${view.review.decision} · ${view.review.reason}（${reasons[view.review.reason] || ""}）`),
    node("p", `采集模式：${modeLabels[view.review.mode] || view.review.mode} · 追问推翻确认：${view.review.question_reversed ? "是" : "否"}`),
  ];
  if (h.available === false) {
    parts.push(node("p", h.notice || "未挂载本地官方数据目录。", "muted"));
  } else {
    parts.push(
      node("p", `历史机审：${h.machine_verdict} · 历史人审：${h.human_verdict} · 真实档位：${h.tier} 档`),
      node("p", `基线分：${h.baseline_score} · 基线归因：${h.top3_reasons}`),
      node("p", `历史人审备注：${h.human_note || "无"}`)
    );
  }
  parts.push(node("p", `裁决审计散列：${view.review.sha256.slice(0, 12)}`, "muted"));
  byId("reveal").replaceChildren(...parts);

  const nextId = nextUnreviewedId(view.case_id);
  byId("next-after-review").disabled = !nextId;
  byId("next-after-review").textContent = nextId ? `进入下一条未审案例 (${nextId}) →` : "当前队列已全部完成";
}

function render(next) {
  view = next;
  if (view.progress) updateDualCounters(view.progress);
  if (view.review) sessionCompleted.add(view.case_id);
  showQueue();
  show("workspace", true);

  const pr = view.priority || {};
  text("priority-badge", pr.in_priority_28 ? `优先队列 #${String(pr.priority_rank).padStart(2, "0")}` : `全量队列 #${pr.priority_rank || "-"}`);
  const cBadge = byId("conflict-badge");
  cBadge.textContent = pr.conflict_level || "常规";
  cBadge.className = `badge conflict-badge ${conflictClass(pr.conflict_level)}`;
  text("role-badge", pr.direction_role || "常规复核");
  text("fit", view.fit_window_label);
  text("case-title", view.case_id);
  text("summary", view.summary);
  text("tension-summary", pr.tension_summary || "");

  showProfile();
  showCounter();
  showQuestions();
  showReview();
}

function hideOriginal() {
  text("original", "");
  show("original", false);
  text("original-toggle", "查看本地原始行（仅内存）");
}

async function loadMacro(region) {
  macroAttempted.add(view.case_id);
  text("evidence", "正在校验 robots 并查询公开统计...");
  const query = {
    main_cate: view.profile.category_group,
    style_theme: "未指定",
    season_scene: "未指定",
    region,
  };
  try {
    render(await api("macro", {case_id: view.case_id, query}));
  } catch (error) {
    showCounter();
    throw error;
  }
}

async function openCase(id) {
  hideOriginal();
  byId("native").open = false;
  byId("question").value = "";
  byId("question-reversed").checked = false;
  syncDecisionUI("");
  syncReasonUI("");
  byId("region").value = "中国大陆";
  render(await api("open", {case_id: id}));
  if (!view.review && !macroAttempted.has(id)) {
    await loadMacro("中国大陆");
  }
}

async function askQuestion(questionText, ensureMacro = false) {
  if (ensureMacro && !view.evidence && !view.review) {
    await loadMacro(byId("region").value || "中国大陆");
  }
  try {
    render(await api("question", {case_id: view.case_id, question: questionText, config}));
    byId("question").value = "";
  } catch (error) {
    mode(replayMode, "provider_failure");
    setNotice("追问未完成。请使用粗粒度业务问题，不要包含商品/店铺/供应商原始编号或字段名。");
  }
}

function renderPresets() {
  byId("preset-buttons").replaceChildren(...presets.map((item) => {
    const btn = node("button", item.label, "preset-btn");
    btn.type = "button";
    btn.title = item.question;
    btn.addEventListener("click", () => operation(() => askQuestion(item.question, item.id === "macro")));
    return btn;
  }));
}

function renderReasonChips() {
  const entries = Object.entries(reasons);
  byId("reason").replaceChildren(
    new Option("请选择理由", ""),
    ...entries.map(([code, label]) => new Option(`${code} · ${label}`, code))
  );
  byId("reason-chips").replaceChildren(...entries.map(([code, label]) => {
    const chip = node("button", `${code} ${label}`, "reason-chip");
    chip.type = "button";
    chip.dataset.code = code;
    chip.addEventListener("click", () => syncReasonUI(code));
    return chip;
  }));
}

byId("tab-priority").addEventListener("click", () => { queueTab = "priority"; showQueue(); });
byId("tab-all").addEventListener("click", () => { queueTab = "all"; showQueue(); });
byId("filter").addEventListener("input", showQueue);
byId("next-unreviewed").addEventListener("click", () => operation(async () => {
  const nextId = nextUnreviewedId(view?.case_id);
  if (nextId) await openCase(nextId);
  else setNotice("所有 40 个案例均已记录完成。");
}));
byId("next-after-review").addEventListener("click", () => operation(async () => {
  const nextId = nextUnreviewedId(view?.case_id);
  if (nextId) await openCase(nextId);
}));
byId("macro-button").addEventListener("click", () => operation(() => loadMacro(byId("region").value)));
byId("stance-allow").addEventListener("click", () => operation(async () => {
  render(await api("stance", {case_id: view.case_id, decision: "放行"}));
}));
byId("stance-reject").addEventListener("click", () => operation(async () => {
  render(await api("stance", {case_id: view.case_id, decision: "驳回"}));
}));
byId("decision-allow").addEventListener("click", () => syncDecisionUI("放行"));
byId("decision-reject").addEventListener("click", () => syncDecisionUI("驳回"));
byId("question-form").addEventListener("submit", (event) => {
  event.preventDefault();
  operation(() => askQuestion(byId("question").value));
});
byId("review-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!byId("decision").value || !byId("reason").value) {
    setNotice("请先选择最终裁决（放行/驳回）和 R01–R12 原因码。");
    return;
  }
  operation(async () => {
    render(await api("review", {
      case_id: view.case_id,
      decision: byId("decision").value,
      reason: byId("reason").value,
      question_reversed: byId("question-reversed").checked,
    }));
    byId("review-title").scrollIntoView({block: "nearest"});
  });
});
byId("original-toggle").addEventListener("click", () => operation(async () => {
  if (!byId("original").hidden) {
    hideOriginal();
    return;
  }
  const local = await api("original", {case_id: view.case_id});
  text("original", JSON.stringify(local.original, null, 2));
  show("original", true);
  text("original-toggle", "关闭并清空本地原始行");
}));

const settingFields = {base_url: "base-url", api_key: "api-key", model: "model", mode: "api-mode"};
const drawer = byId("settings");
byId("settings-open").addEventListener("click", () => {
  for (const [key, id] of Object.entries(settingFields)) {
    byId(id).value = key === "api_key" ? "" : (config[key] || "");
  }
  text("config-state", config.api_key ? "本页内存已有 API Key。留空应用会保留它。" : "本页内存没有 API Key（将回退服务端环境变量）。");
  drawer.showModal();
});
byId("settings-close").addEventListener("click", () => drawer.close());
drawer.addEventListener("close", () => { byId("api-key").value = ""; });
byId("settings-clear").addEventListener("click", () => { config = {}; drawer.close(); });
byId("settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const current = Object.fromEntries(Object.entries(settingFields).map(([key, id]) => [key, byId(id).value.trim()]));
  current.api_key ||= config.api_key || "";
  config = current;
  drawer.close();
});

operation(async () => {
  const start = await api("session");
  token = start.token;
  queue = start.queue;
  prioritySummary = start.priority_summary;
  presets = start.presets || [];
  reasons = start.reasons || {};
  offline = Boolean(start.offline);
  runKind = start.run_kind || "preflight";
  hasOfficialData = Boolean(start.has_official_data);

  const runs = {
    preflight: "预检模式",
    buyer: "正式买手实采",
    simulated: "模拟模式",
    mechanism_replay_40: "40案机制覆盖回放",
    h2_auto_blind: "H2自动盲测",
  };
  const stage = start.stage === "final" ? "终版 p85" : start.stage === "candidate" ? "候补" : start.version;
  text("run-label", `本地审核 · ${stage} · ${runs[runKind] || runKind}${hasOfficialData ? "" : " · 纯脱敏模式"}`);
  if (runKind !== "buyer" || offline) {
    text(
      "mode-banner",
      `当前会话为「${runs[runKind] || runKind}${offline ? " / 离线" : ""}」：审计链正常写入，但不会计入顶部 live_human_api 真人双进度计数器。`
    );
    show("mode-banner", true);
  }
  updateDualCounters(start.progress);
  renderPresets();
  renderReasonChips();
  showQueue();
  const initialCase = nextUnreviewedId() || queue[0].case_id;
  await openCase(initialCase);
}, "工作台加载失败，请检查本地服务与输入包。");
