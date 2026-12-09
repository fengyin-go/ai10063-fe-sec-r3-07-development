/*
 * 模板发布席前端逻辑（原生 ES module）。
 * 所有来自服务端的正文/名称/证据文本一律走 textContent / createTextNode，
 * 保证“标记以原文显示”，绝不把模板原文拼进 innerHTML。
 * 策略预览的 live DOM 由 window.PublishPolicy.renderSafe 按规则构建。
 */
const $ = (id) => document.getElementById(id);

const PRIMARY_CANDIDATE = "cand-exc-1";
const CONFLICT_TEMPLATE = "tpl-same-exc";

const S = {
  data: null,
  tid: CONFLICT_TEMPLATE,
  profile: "full",
  actor: "admin",
  report: null,
  domSource: null,
};

let toastTimer = null;
function toast(message, isError = false) {
  const node = $("toast");
  node.textContent = message;
  node.classList.toggle("error", !!isError);
  node.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("show"), 4200);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const ctype = res.headers.get("content-type") || "";
  const body = ctype.includes("application/json") ? await res.json().catch(() => ({})) : {};
  if (!res.ok) {
    throw new Error(body.detail || body.message || `请求失败（HTTP ${res.status}）：${path}`);
  }
  return body;
}
const post = (path, payload = {}) =>
  api(path, { method: "POST", body: JSON.stringify(payload) });

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function clear(node) {
  node.replaceChildren();
  return node;
}
function badge(text, tone = "gray") {
  return el("span", `badge ${tone}`, text);
}
function esc(s) {
  return String(s ?? "");
}

function templateById(id) {
  return S.data?.templates?.find((t) => t.id === id) || null;
}
function licenseById(id) {
  return S.data?.licenses?.find((l) => l.id === id) || null;
}
function reviewerById(id) {
  return S.data?.reviewers?.find((r) => r.id === id) || null;
}
function candidateById(id) {
  return S.data?.candidates?.find((c) => c.id === id) || null;
}

function grantsFor(tid) {
  return (S.data?.grants || [])
    .filter((g) => g.template_id === tid)
    .map((g) => ({ ...g, _custodian: reviewerById(g.custodian_id) || { active: false } }));
}

// ---------------------------------------------------------------- 渲染
function renderTemplates() {
  const list = clear($("template-list"));
  for (const t of S.data.templates) {
    const lic = licenseById(t.license_id);
    const card = el("button", `template-item${t.id === S.tid ? " active" : ""}`);
    card.type = "button";
    card.dataset.templateId = t.id;
    const name = el("div", "t-name", t.name);
    const meta = el("div", "t-meta");
    meta.append(
      badge(lic?.name || t.license_id, t.license_id === "lic-exc" ? "teal" : "blue"),
      el("span", "", `正文 sha256 ${t.body_sha256.slice(0, 12)}…`),
      el("span", "", `v${t.version_no}`),
    );
    card.append(name, meta);
    card.addEventListener("click", () => selectTemplate(t.id));
    list.append(card);
  }
}

function renderEditor() {
  const t = templateById(S.tid);
  if (!t) return;
  $("editor-title").textContent = `模板编辑器 · ${t.name}（${t.id}）`;
  const ta = $("template-source");
  if (document.activeElement !== ta) ta.value = t.body;
  $("source-view").textContent = t.body;
  $("save-status").textContent =
    `当前服务端版本 v${t.version_no} · sha256 ${t.body_sha256} · 最近更新 ${t.updated_at}`;
  const exportLink = $("btn-export");
  exportLink.href = `/api/publish/templates/${encodeURIComponent(t.id)}/export`;
  exportLink.setAttribute("download", `${t.id}.html`);
}

function renderLicenseInfo() {
  const t = templateById(S.tid);
  const lic = licenseById(t?.license_id);
  const dl = clear($("license-info"));
  const rows = [
    ["模板", t ? `${t.name}（${t.id}）` : "—"],
    ["绑定许可", lic ? `${lic.name}（${lic.id}）` : "—"],
    ["许可类型", lic?.kind === "exception" ? "单份例外许可（需有效凭据）" : "标准许可"],
    ["基础允许", Object.keys(lic?.base_allowed || lic?.allowed || {}).join("、") || "—"],
    ["例外范围", lic?.exception_scope
      ? Object.entries(lic.exception_scope).map(([tag, attrs]) => `${tag}[${attrs.join(",")}]`).join("；")
      : "无"],
    ["规则档位", S.profile === "base_only" ? "规则降级 base_only（停用例外）" : "full（许可+有效凭据）"],
  ];
  for (const [k, v] of rows) {
    const dt = el("dt", "", k);
    const dd = el("dd", "", v);
    dl.append(dt, dd);
  }
}

function renderEffectiveGrants() {
  const box = clear($("grants-effective"));
  const lic = licenseById(templateById(S.tid)?.license_id);
  const { effectiveGrants } = window.PublishPolicy.buildRules(
    lic, grantsFor(S.tid), S.profile,
  );
  if (!effectiveGrants.length) {
    box.append(el("span", "badge red", S.profile === "base_only"
      ? "规则降级：例外附加项已停用"
      : "无有效例外凭据"));
    return;
  }
  for (const g of effectiveGrants) {
    const card = el("div", "entity-card");
    card.style.marginBottom = "6px";
    const head = el("div", "ec-head");
    head.append(el("div", "ec-name", `凭据 ${g.credential}（${g.id}）`), badge("生效中", "green"));
    const meta = el("div", "ec-meta",
      `保管/签发人：${reviewerById(g.custodian_id)?.name || g.custodian_id}（${g.custodian_id}） · 作用模板 ${g.template_id}`);
    const scope = el("div");
    for (const [tag, attrs] of Object.entries(g.scope || {})) {
      scope.append(el("span", "tag-chip", `${tag}[${(attrs || []).join(", ")}]`));
    }
    card.append(head, meta, scope);
    box.append(card);
  }
}

function renderReport(report, domSource) {
  S.report = report;
  S.domSource = domSource ?? report?.text?.raw ?? templateById(S.tid)?.body ?? "";
  const banner = $("preview-verdict");
  clear(banner);
  if (!report) {
    banner.className = "verdict-banner muted";
    banner.textContent = "尚未回放";
  } else if (report.verdict === "pass") {
    banner.className = "verdict-banner pass";
    banner.textContent = `✅ 回放通过（${report.profile} · ${report.license_id}）：当前许可覆盖全部 ${report.nodes.length} 个元素节点`;
  } else {
    banner.className = "verdict-banner blocked";
    banner.textContent = `⛔ 回放拦截（${report.profile} · ${report.license_id}）：${report.violations.length} 项未被当前许可覆盖，相关元素不得发布`;
  }

  const ae = clear($("allowed-elements"));
  if (report?.allowed_elements?.length) {
    for (const tag of report.allowed_elements) {
      ae.append(el("span", "tag-chip", `${tag} ×${report.element_counts?.[tag] ?? 1}`));
    }
  } else {
    ae.append(badge("无", "gray"));
  }

  const aa = clear($("allowed-attrs"));
  if (report?.allowed_attributes?.length) {
    const seen = new Set();
    for (const a of report.allowed_attributes) {
      const key = `${a.tag}@${a.attr}`;
      if (seen.has(key)) continue;
      seen.add(key);
      aa.append(el("span", "tag-chip attr", `${key}="${a.value}"`));
    }
  } else {
    aa.append(badge("（无属性被允许）", "gray"));
  }

  const vlist = clear($("violations"));
  if (!report?.violations?.length) {
    const li = el("li", "", "无违规：所有元素与属性均被当前许可覆盖");
    li.style.color = "var(--green)";
    vlist.append(li);
  } else {
    for (const v of report.violations) {
      vlist.append(el("li", "", v.message || `${v.code} ${v.path}`));
    }
  }

  $("text-raw").textContent = `源码原文（保存/导出的同一文字）：\n${report?.text?.raw ?? S.domSource ?? ""}`;
  $("text-dom").textContent = `真实浏览器 DOM textContent（实体已解码）：\n${report?.text?.dom_text ?? ""}`;

  // 用浏览器真实 DOM 策略构建预览 live DOM
  const domBox = $("preview-dom");
  const lic = licenseById(templateById(S.tid)?.license_id);
  if (lic && S.domSource) {
    window.PublishPolicy.renderSafe(domBox, S.domSource, lic, grantsFor(S.tid), S.profile);
    decoratePreviewDom(domBox);
  }
}

function decoratePreviewDom(container) {
  for (const node of container.querySelectorAll("*")) {
    if (node.tagName.toLowerCase() === "x-harmless-note") {
      node.classList.add("dom-tag");
      const mark = el("span", "dom-note-badge", "例外覆盖的未知标记");
      node.appendChild(mark);
    } else {
      node.classList.add("dom-tag");
    }
  }
}

function renderReviewers() {
  const box = clear($("reviewer-list"));
  for (const r of S.data.reviewers) {
    const card = el("div", `entity-card${r.active ? "" : " revoked"}`);
    const head = el("div", "ec-head");
    head.append(el("div", "ec-name", `${r.name} · ${r.label}`),
      badge(r.active ? "权限有效" : "权限已撤销", r.active ? "green" : "red"));
    const meta = el("div", "ec-meta", `${r.id} · 角色 ${r.role} · 权限：${r.permissions.join("、")}`);
    const actions = el("div", "ec-actions");
    if (r.id === "rev-old" || r.role === "exception_reviewer") {
      const btn = el("button", `btn danger small`, r.active ? "撤销该审核人权限" : "已撤销");
      btn.type = "button";
      btn.dataset.testid = `revoke-${r.id}`;
      btn.dataset.reviewerId = r.id;
      btn.disabled = !r.active;
      actions.append(btn);
    }
    card.append(head, meta, actions);
    box.append(card);
  }
}

function renderGrants() {
  const box = clear($("grant-list"));
  for (const g of [...S.data.grants].reverse()) {
    const card = el("div", "entity-card");
    card.style.marginBottom = "8px";
    const tone = g.status === "active" ? "green" : g.status === "pending" ? "amber" : g.status === "suspended" ? "red" : "gray";
    const head = el("div", "ec-head");
    head.append(el("div", "ec-name", `${g.credential} · ${g.id}`), badge(grantStatusLabel(g.status), tone));
    const meta = el("div", "ec-meta",
      `模板 ${g.template_id} · 保管人 ${reviewerById(g.custodian_id)?.name || g.custodian_id}（${g.custodian_id}）` +
      (g.reissued_from ? ` · 重发自 ${g.reissued_from}` : "") +
      (g.suspend_reason ? ` · ${g.suspend_reason}` : "") +
      (g.note ? ` · ${g.note}` : ""));
    const scope = el("div");
    for (const [tag, attrs] of Object.entries(g.scope || {})) {
      scope.append(el("span", "tag-chip", `${tag}[${(attrs || []).join(", ")}]`));
    }
    const actions = el("div", "ec-actions");
    if (g.status === "pending") {
      const approve = el("button", "btn secondary small", "签发生效");
      approve.type = "button";
      approve.dataset.testid = `approve-${g.id}`;
      approve.dataset.grantId = g.id;
      actions.append(approve);
    }
    if (g.status === "active") {
      const revoke = el("button", "btn ghost small", "撤销凭据");
      revoke.type = "button";
      revoke.dataset.testid = `revoke-grant-${g.id}`;
      revoke.dataset.grantId = g.id;
      actions.append(revoke);
    }
    card.append(head, meta, scope, actions);
    box.append(card);
  }
}

function grantStatusLabel(s) {
  return { active: "有效", pending: "重发中/待签发", suspended: "随保管人撤销失效", revoked: "已撤销", superseded: "被新凭据取代" }[s] || s;
}

function renderCandidate() {
  const c = candidateById(PRIMARY_CANDIDATE);
  if (!c) return;
  $("candidate-title").textContent = `${c.title}（${c.id}）`;
  const stateBadge = $("candidate-state");
  const stateTone = {
    awaiting_switch: "amber", draft: "gray", previewed: "blue", blocked: "red",
    frozen: "amber", partial_approved: "teal", approved: "blue", published: "green",
  }[c.state] || "gray";
  stateBadge.className = `badge ${stateTone}`;
  stateBadge.textContent = candidateStateLabel(c.state);
  const owner = reviewerById(c.owner_id);
  $("candidate-meta").innerHTML = "";
  const meta = $("candidate-meta");
  meta.append(
    document.createTextNode(`模板 ${c.template_id} · 正文 sha ${c.body_sha256.slice(0, 12)}… · 负责人 ${owner?.name || c.owner_id}（${c.owner_id}） · 更新 ${c.updated_at}`),
  );
  if (c.frozen_snapshot) {
    meta.append(el("br"));
    meta.append(el("span", "badge amber", `冻结快照已锁定（此前状态 ${c.frozen_snapshot.state_before}，sha 一致）`));
  }
  $("btn-resume").disabled = c.state !== "frozen";
  $("btn-publish").disabled = c.state !== "approved";
  $("btn-approve-full").disabled = c.state === "published";
  $("btn-partial-approve").disabled = c.state === "published";
}

function candidateStateLabel(s) {
  return {
    awaiting_switch: "待切换审核人", draft: "草稿", previewed: "已预览通过",
    blocked: "被策略拦截", frozen: "已冻结·等待确认", partial_approved: "例外无关部分已批准",
    approved: "全量已批准", published: "已发布",
  }[s] || s;
}

function renderRemaining() {
  const box = clear($("remaining-records"));
  const c = candidateById(PRIMARY_CANDIDATE);
  const records = c?.remaining_records || [];
  if (!records.length) {
    box.append(el("div", "entity-card", "当前没有未闭合的剩余记录。"));
    return;
  }
  for (const r of records) {
    const card = el("div", "entity-card");
    const head = el("div", "ec-head");
    head.append(
      el("div", "ec-name", `剩余记录 ${r.id} · <${r.element}>`),
      badge(r.status === "resolved" ? "已闭合" : "待负责", r.status === "resolved" ? "green" : "red"),
    );
    const owner = reviewerById(r.owner_id);
    const meta = el("div", "ec-meta",
      `负责人：${r.owner_name || owner?.name}（${r.owner_id}）｜任务：${r.task}｜原因：${r.reason}` +
      (r.resolution ? `｜解决：${r.resolution}` : ""));
    card.append(head, meta);
    box.append(card);
  }
}

function renderSamples() {
  const box = clear($("reusable-samples"));
  for (const s of S.data.samples) {
    const card = el("div", "entity-card");
    const head = el("div", "ec-head");
    const usableNow = s.usable_under_current_license;
    head.append(el("div", "ec-name", `${s.name}（${s.id}）`),
      badge(usableNow ? "当前许可下仍可复用" : "样本可复用·发布需有效例外", usableNow ? "green" : "amber"));
    const meta = el("div", "ec-meta",
      `构造 ${s.construct} <${s.tag}>｜许可范围 ${s.license_scope}｜${s.reuse_condition}｜证据 ${s.artifact_bundle}` +
      (s.captured ? `｜已捕获真实 DOM${s.screenshot ? `｜截图 ${s.screenshot}` : ""}` : "｜待浏览器回归捕获"));
    card.append(head, meta);
    box.append(card);
  }
}

function renderReleases() {
  const box = clear($("release-list"));
  for (const r of [...S.data.releases].reverse()) {
    const card = el("div", "entity-card");
    card.style.marginBottom = "10px";
    const head = el("div", "ec-head");
    const title = el("div", "ec-name", `${r.id} · ${r.version} · ${r.kind === "partial" ? "部分发布（例外无关）" : "全量发布"}`);
    const tones = { published: "green", available: "teal" };
    head.append(title, badge(r.availability === "available" ? "继续可用" : r.status, r.availability === "available" ? "green" : "gray"));
    const meta = el("div", "ec-meta",
      `模板 ${r.template_id}｜发布于 ${r.published_at}｜发布人 ${r.published_by}` +
      (r.license_snapshot?.credential ? `｜凭据 ${r.license_snapshot.credential}` : "") +
      (r.note ? `｜${r.note}` : ""));
    const actions = el("div", "ec-actions");
    const exportA = el("a", "btn secondary small", "⬇ 导出该版本原文");
    exportA.href = `/api/publish/releases/${encodeURIComponent(r.id)}/export`;
    exportA.setAttribute("download", `${r.id}.html`);
    exportA.dataset.testid = `release-export-${r.id}`;
    const rollback = el("button", "btn ghost small", "↩ 回滚为新候选");
    rollback.type = "button";
    rollback.dataset.testid = `rollback-${r.id}`;
    rollback.dataset.releaseId = r.id;
    actions.append(exportA, rollback);
    card.append(head, meta, actions);
    box.append(card);
  }
}

function renderTimeline() {
  const ul = clear($("timeline"));
  for (const item of [...S.data.timeline].reverse().slice(0, 60)) {
    const li = el("li");
    li.append(
      el("span", "t-at", (item.at || "").replace("T", " ").slice(0, 19)),
      el("span", "t-actor", item.actor),
      el("span", "t-detail", `${item.action} → ${item.target}：${item.detail}`),
    );
    ul.append(li);
  }
}

function renderFlowSteps() {
  const c = candidateById(PRIMARY_CANDIDATE);
  const oldRevoked = !reviewerById("rev-old")?.active;
  const newGrantActive = S.data.grants.some(
    (g) => g.custodian_id === "rev-new" && g.status === "active",
  );
  const checks = {
    seed: true,
    revoke: !!oldRevoked,
    blocked: (c?.checks || []).some((k) => k.verdict === "blocked") || S.report?.verdict === "blocked",
    partial: !!c?.approvals.some((a) => a.kind === "partial") || S.data.releases.some((r) => r.candidate_id === PRIMARY_CANDIDATE && r.kind === "partial"),
    freeze: c?.state === "frozen" || !!c?.frozen_at,
    reissue: !!newGrantActive,
    publish: c?.state === "published",
  };
  const order = ["seed", "revoke", "blocked", "partial", "freeze", "reissue", "publish"];
  const steps = $("flow-steps").querySelectorAll(".flow-step");
  let currentMarked = false;
  steps.forEach((node) => {
    const key = node.dataset.step;
    node.classList.remove("done", "current");
    if (checks[key]) node.classList.add("done");
    else if (!currentMarked && order.indexOf(key) === order.findIndex((k) => !checks[k])) {
      node.classList.add("current");
      currentMarked = true;
    }
  });
}

async function loadEvidence() {
  const box = clear($("evidence-list"));
  try {
    const data = await api("/api/publish/evidence");
    for (const item of data.items) {
      const row = el("div", "evidence-row");
      const info = el("div");
      info.append(el("div", "er-title", item.title || item.file));
      info.append(el("div", "er-meta", `${item.file} · ${item.exists ? `${item.size} bytes` : "尚未生成（运行回归）"}`));
      row.append(info, el("span", "spacer"));
      if (item.exists) {
        const view = el("a", "btn secondary small", "查看 JSON");
        view.href = `/api/publish/evidence-file/${encodeURIComponent(item.file)}`;
        view.target = "_blank";
        view.rel = "noopener";
        row.append(view);
      }
      box.append(row);
    }
  } catch (e) {
    box.append(el("div", "entity-card", `证据索引读取失败：${e.message}`));
  }
}

function renderAll() {
  renderTemplates();
  renderEditor();
  renderLicenseInfo();
  renderEffectiveGrants();
  renderReviewers();
  renderGrants();
  renderCandidate();
  renderRemaining();
  renderSamples();
  renderReleases();
  renderTimeline();
  renderFlowSteps();
}

// ---------------------------------------------------------------- 动作
async function selectTemplate(id) {
  S.tid = id;
  S.report = null;
  renderTemplates();
  renderEditor();
  renderLicenseInfo();
  renderEffectiveGrants();
  await runReplay();
}

async function runReplay(profileOverride) {
  S.profile = profileOverride || $("rule-profile").value;
  $("rule-profile").value = S.profile;
  renderLicenseInfo();
  renderEffectiveGrants();
  const btn = $("btn-replay");
  btn.setAttribute("aria-busy", "true");
  try {
    const resp = await post(`/api/publish/templates/${encodeURIComponent(S.tid)}/check`, {
      profile: S.profile, actor: $("actor-select").value,
    });
    renderReport(resp.report);
    renderFlowSteps();
    return resp.report;
  } catch (e) {
    toast(e.message, true);
    return null;
  } finally {
    btn.removeAttribute("aria-busy");
  }
}

async function refresh() {
  S.data = await api("/api/publish/state");
  renderAll();
  await loadEvidence();
}

async function guarded(fn, okMessage) {
  try {
    const result = await fn();
    if (okMessage) toast(okMessage);
    await refresh();
    await runReplay();
    return result;
  } catch (e) {
    toast(e.message, true);
    throw e;
  }
}

function bindEvents() {
  $("actor-select").addEventListener("change", (e) => { S.actor = e.target.value; });
  $("rule-profile").addEventListener("change", () => runReplay());

  $("btn-reset").addEventListener("click", async () => {
    try {
      await post("/api/publish/reset", {});
      S.tid = CONFLICT_TEMPLATE;
      $("rule-profile").value = "full";
      S.profile = "full";
      toast("场景已重置为 S11 初始冲突现场");
      await refresh();
      await selectTemplate(CONFLICT_TEMPLATE);
    } catch (e) { toast(e.message, true); }
  });

  $("btn-conflict-demo").addEventListener("click", async () => {
    const btn = $("btn-conflict-demo");
    btn.setAttribute("aria-busy", "true");
    try {
      const demo = await post("/api/publish/scenario/conflict-demo", {});
      S.data = demo.state;
      renderAll();
      await loadEvidence();
      const failed = demo.trace.filter((t) => !t.ok);
      toast(failed.length ? `冲突流程完成但有 ${failed.length} 步失败，见时间线` : "完整冲突流程已执行：撤销→部分批准→冻结→重发→发布，旧版本保留");
      await runReplay("full");
    } catch (e) { toast(e.message, true); } finally {
      btn.removeAttribute("aria-busy");
    }
  });

  $("btn-save").addEventListener("click", async () => {
    const body = $("template-source").value;
    try {
      const resp = await post(`/api/publish/templates/${encodeURIComponent(S.tid)}/save`, {
        body, actor: $("actor-select").value,
      });
      toast(`已保存 ${resp.template.name} v${resp.template.version_no}，标记原文原样保留`);
      await refresh();
      $("template-source").value = body;
      $("source-view").textContent = body;
      $("save-status").textContent = `已保存 v${resp.template.version_no} · sha256 ${resp.body_sha256}`;
    } catch (e) { toast(e.message, true); }
  });

  $("btn-reopen").addEventListener("click", async () => {
    try {
      const data = await api(`/api/publish/templates/${encodeURIComponent(S.tid)}/reopen`);
      $("template-source").value = data.body;
      $("source-view").textContent = data.body;
      const allMarkers = data.marker_summary.every((m) => m.as_text);
      $("save-status").textContent = `重开读取成功 · sha256 ${data.body_sha256} · 四类标记均以原文存在：${allMarkers ? "是" : "否"}`;
      toast(allMarkers ? "重开完成：所有标记均以原文显示" : "警告：部分标记未在原文中检出", !allMarkers);
    } catch (e) { toast(e.message, true); }
  });

  $("btn-replay").addEventListener("click", () => runReplay());

  $("btn-revoke-old").addEventListener("click", () =>
    guarded(() => post("/api/publish/reviewers/rev-old/revoke", {
      actor: $("actor-select").value, reason: "候选 C-EXC-1 尚待切换，撤销旧审核人权限",
    }), "已撤销旧审核人周敬之权限，其保管的 EXC-S11-0007 立即失效"));

  $("btn-approve-draft").addEventListener("click", async () => {
    const draft = S.data.grants.find((g) => g.id === "grp-new-draft" && g.status === "pending");
    if (!draft) { toast("没有待签发的重发草稿（可能已被新凭据取代）"); return; }
    await guarded(() => post(`/api/publish/grants/${draft.id}/approve`, { actor: "admin" }),
      `草稿凭据 ${draft.credential} 已签发生效`);
  });

  $("btn-reissue-new").addEventListener("click", () =>
    guarded(() => post("/api/publish/grants/reissue", {
      template_id: CONFLICT_TEMPLATE, reviewer_id: "rev-new", actor: "rev-new",
      note: "继任审核人林澈重发单份例外凭据",
    }), "新审核人已重发例外凭据，未知标记恢复覆盖"));

  $("btn-cand-check").addEventListener("click", async () => {
    try {
      const resp = await post(`/api/publish/candidates/${PRIMARY_CANDIDATE}/check`, {
        profile: $("rule-profile").value, actor: $("actor-select").value,
      });
      const c = candidateById(PRIMARY_CANDIDATE);
      renderReport(resp.report, c?.body_snapshot);
      renderCandidate();
      renderFlowSteps();
      toast(resp.ok ? "候选回放通过" : `候选回放拦截：${resp.report.violations.length} 项未覆盖`, !resp.ok);
    } catch (e) { toast(e.message, true); }
  });

  $("btn-freeze").addEventListener("click", () =>
    guarded(() => post(`/api/publish/candidates/${PRIMARY_CANDIDATE}/freeze`, {
      actor: $("actor-select").value, reason: "冻结当前候选，等待撤销/重发冲突确认",
    }), "候选已冻结，正文快照锁定"));

  $("btn-resume").addEventListener("click", () =>
    guarded(() => post(`/api/publish/candidates/${PRIMARY_CANDIDATE}/resume`, {
      actor: $("actor-select").value,
    }), "冻结已解除"));

  $("btn-partial-approve").addEventListener("click", async () => {
    try {
      const resp = await post(`/api/publish/candidates/${PRIMARY_CANDIDATE}/approve-partial`, {
        actor: $("actor-select").value,
      });
      toast(`${resp.message}；生成 ${resp.release.id}，剩余记录负责人：${resp.owner?.name || "—"}`);
      await refresh();
      await runReplay();
    } catch (e) { toast(e.message, true); }
  });

  $("btn-approve-full").addEventListener("click", async () => {
    try {
      const resp = await post(`/api/publish/candidates/${PRIMARY_CANDIDATE}/approve`, {
        actor: $("actor-select").value,
      });
      if (!resp.ok) {
        renderReport(resp.check, candidateById(PRIMARY_CANDIDATE)?.body_snapshot);
        toast(resp.message, true);
        await refresh();
        return;
      }
      toast(resp.message);
      await refresh();
      await runReplay();
    } catch (e) { toast(e.message, true); }
  });

  $("btn-publish").addEventListener("click", async () => {
    try {
      const resp = await post(`/api/publish/candidates/${PRIMARY_CANDIDATE}/publish`, {
        actor: $("actor-select").value,
      });
      if (!resp.ok) { toast(resp.message || "发布被拦截", true); return; }
      toast(`${resp.message}：${resp.release.id}（${resp.release.version}）`);
      await refresh();
      await runReplay();
    } catch (e) { toast(e.message, true); }
  });

  // 事件委托：凭据卡片按钮
  $("grant-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-grant-id]");
    if (!btn) return;
    const gid = btn.dataset.grantId;
    try {
      if (btn.dataset.testid.startsWith("approve-")) {
        await post(`/api/publish/grants/${gid}/approve`, { actor: "admin" });
        toast(`凭据 ${gid} 已生效`);
      } else {
        await post(`/api/publish/grants/${gid}/revoke`, { actor: "admin", reason: "发布席人工撤销" });
        toast(`凭据 ${gid} 已撤销`);
      }
      await refresh();
      await runReplay();
    } catch (err) { toast(err.message, true); }
  });

  // 事件委托：审核人撤销按钮
  $("reviewer-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-reviewer-id]");
    if (!btn) return;
    const rid = btn.dataset.reviewerId;
    try {
      const resp = await post(`/api/publish/reviewers/${rid}/revoke`, {
        actor: "admin", reason: "发布席人工撤销权限",
      });
      toast(`${resp.message}；连带停用：${(resp.suspended_grants || []).join("、") || "无"}`);
      await refresh();
      await runReplay();
    } catch (err) { toast(err.message, true); }
  });

  // 事件委托：版本回滚
  $("release-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-release-id]");
    if (!btn) return;
    try {
      const resp = await post(`/api/publish/releases/${btn.dataset.releaseId}/rollback`, { actor: "admin" });
      toast(resp.message);
      await refresh();
    } catch (err) { toast(err.message, true); }
  });
}

// ---------------------------------------------------------------- 启动
async function main() {
  bindEvents();
  S.data = await api("/api/publish/state");
  renderAll();
  await loadEvidence();
  await runReplay("full");
  window.__PUBLISH_DESK__ = {
    get state() { return S.data; },
    selectedTemplate: () => S.tid,
    profile: () => S.profile,
    report: () => S.report,
    runReplay,
    policy: window.PublishPolicy,
  };
  $("desk-ready").textContent = "ready";
  document.documentElement.dataset.deskReady = "true";
}

main().catch((e) => {
  toast(`发布席初始化失败：${e.message}`, true);
  $("desk-ready").textContent = "error";
  document.documentElement.dataset.deskReady = "error";
});
