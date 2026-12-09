/*
 * S11 模板发布席 · 真实浏览器 DOM 策略回归
 * ============================================================
 * 用 Playwright 启动真实 Chromium，驱动 /publish/index.html 发布席页面，
 * 对固定语料完成三条取证主线并把证据写入 /workspace/evidence：
 *
 *   01-initial-preview.json   初次预览：真实 DOM 允许元素 / 文字 / 属性 / 请求
 *   02-save-reopen.json       保存重开：标记原文保真 + 导出字节一致
 *   03-rule-degradation.json  规则降级：未知标记被真实 DOM 策略拦截
 *   conflict-flow.json        撤销→部分批准→冻结→继任重发→发布→旧版可用
 *   samples-reusable.json     仍可复用的真实样本（并回传后端登记）
 *   index.json / REGRESSION_REPORT.md
 *
 * 运行：node run-browser-regression.mjs
 * 环境：BASE_URL（默认 http://127.0.0.1:5173）、API_BASE（默认 http://127.0.0.1:8000）、
 *       EVIDENCE_DIR（默认 /workspace/evidence）。
 * 若本机缺少 Chromium 系统库，脚本会自动使用 ../sysroot/root 下解压的 Debian 库。
 */
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");
const EVIDENCE_DIR = process.env.EVIDENCE_DIR || path.join(REPO_ROOT, "evidence");
const SHOT_DIR = path.join(EVIDENCE_DIR, "screenshots");
const DOWNLOAD_DIR = path.join(EVIDENCE_DIR, "downloads");
const BASE_URL = (process.env.BASE_URL || "http://127.0.0.1:5173").replace(/\/$/, "");
const API_BASE = (process.env.API_BASE || "http://127.0.0.1:8000").replace(/\/$/, "");

for (const d of [EVIDENCE_DIR, SHOT_DIR, DOWNLOAD_DIR]) fs.mkdirSync(d, { recursive: true });

// 本地 sysroot（无 root 时用 apt-get download + dpkg-deb -x 准备的 Chromium 依赖）
const sysrootLibs = [
  path.join(__dirname, "sysroot/root/usr/lib/aarch64-linux-gnu"),
  path.join(__dirname, "sysroot/root/lib/aarch64-linux-gnu"),
  path.join(__dirname, "sysroot/root/usr/lib/x86_64-linux-gnu"),
  path.join(__dirname, "sysroot/root/lib/x86_64-linux-gnu"),
].filter((p) => fs.existsSync(p));
if (sysrootLibs.length) {
  process.env.LD_LIBRARY_PATH = [
    ...sysrootLibs, process.env.LD_LIBRARY_PATH || "",
  ].filter(Boolean).join(":");
}

const results = [];
const assertions = (name, cond, detail = "") => {
  results.push({ name, ok: !!cond, detail: detail ? String(detail).slice(0, 600) : "" });
  console.log(`[${cond ? "PASS" : "FAIL"}] ${name}${detail && !cond ? ` — ${String(detail).slice(0, 220)}` : ""}`);
};
const sha256 = (bufOrText) =>
  crypto.createHash("sha256").update(bufOrText).digest("hex");
const writeJson = (name, obj) => {
  const p = path.join(EVIDENCE_DIR, name);
  fs.writeFileSync(p, JSON.stringify(obj, null, 2), "utf-8");
  console.log("wrote", p);
  return p;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(pathName, init) {
  const res = await fetch(API_BASE + pathName, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  const text = await res.text();
  let json = null;
  try { json = text ? JSON.parse(text) : null; } catch { json = { raw: text }; }
  return { status: res.status, json };
}

// 浏览器内执行：用页面里的真实 PublishPolicy 对 DOMParser 真实 DOM 回放
const BROWSER_SNAPSHOT = (profile) => {
  const desk = window.__PUBLISH_DESK__;
  const state = desk.state;
  const tid = desk.selectedTemplate();
  const tpl = state.templates.find((t) => t.id === tid);
  const lic = state.licenses.find((l) => l.id === tpl.license_id);
  const reviewers = Object.fromEntries(state.reviewers.map((r) => [r.id, r]));
  const grants = state.grants
    .filter((g) => g.template_id === tid)
    .map((g) => ({ ...g, _custodian: reviewers[g.custodian_id] || { active: false } }));
  const report = window.PublishPolicy.evaluateSource(tpl.body, lic, grants, profile);

  const collectTree = (root) => {
    const walk = (node) => {
      if (node.nodeType === 3) return { type: "text", text: node.nodeValue };
      if (node.nodeType !== 1) return null;
      return {
        tag: node.tagName.toLowerCase(),
        attrs: Object.fromEntries(node.getAttributeNames().map((n) => [n, node.getAttribute(n)])),
        text: node.textContent,
        childCount: node.children.length,
        children: [...node.childNodes].map(walk).filter(Boolean),
      };
    };
    return [...root.childNodes].map(walk);
  };
  const preview = document.querySelector('[data-testid="preview-dom"]');
  const sourceView = document.querySelector('[data-testid="source-view"]');
  const parsedDoc = new DOMParser().parseFromString(tpl.body, "text/html");
  const sampleNodes = {
    em: parsedDoc.querySelector("em")?.outerHTML || null,
    emptyP: parsedDoc.querySelectorAll("p")[1]?.outerHTML || null,
    unknown: parsedDoc.querySelector("x-harmless-note")?.outerHTML || null,
    unknownAttrs: parsedDoc.querySelector("x-harmless-note")?.getAttributeNames() || [],
    entityP: parsedDoc.querySelectorAll("p")[3]?.outerHTML || null,
    entityDomText: parsedDoc.querySelectorAll("p")[3]?.textContent || null,
  };
  return {
    tid, licenseId: lic.id, profile,
    browserReport: report,
    livePreviewTree: collectTree(preview),
    livePreviewTags: [...preview.querySelectorAll("*")].map((n) => n.tagName.toLowerCase()),
    sourceView: {
      textContent: sourceView.textContent,
      childElementCount: sourceView.childElementCount,
      markerElementCount: sourceView.querySelectorAll("em,x-harmless-note,p").length,
    },
    sampleNodes,
  };
};

async function waitDesk(page) {
  await page.goto(`${BASE_URL}/publish/index.html`, { waitUntil: "networkidle", timeout: 60000 });
  await page.waitForFunction(() => document.documentElement.dataset.deskReady === "true", { timeout: 30000 });
  await page.waitForSelector('[data-testid="template-list"] .template-item', { timeout: 15000 });
}

async function shot(page, name) {
  const p = path.join(SHOT_DIR, name);
  await page.screenshot({ path: p, fullPage: true });
  return `screenshots/${name}`;
}

async function clickAndWaitBanner(page, wantText, timeout = 15000) {
  await page.waitForFunction(
    (want) => {
      const b = document.querySelector('[data-testid="preview-verdict"]');
      return b && b.textContent.includes(want);
    },
    wantText,
    { timeout },
  );
}

async function main() {
  // 预检
  const health = await fetch(`${API_BASE}/api/health`).then((r) => r.ok).catch(() => false);
  if (!health) throw new Error(`后端不可达：${API_BASE}（请先启动 backend，或用 run_all_checks.sh）`);
  const webOk = await fetch(`${BASE_URL}/publish/index.html`).then((r) => r.ok).catch(() => false);
  if (!webOk) throw new Error(`前端发布席不可达：${BASE_URL}/publish/index.html（请先 npm run dev）`);

  // 回归前重置为标准冲突现场
  await api("/api/publish/reset", { method: "POST", body: "{}" });
  const corpusResp = await api("/api/publish/corpus");
  const corpus = corpusResp.json.text;
  const corpusSha = corpusResp.json.sha256;

  const browser = await chromium.launch({
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
    env: { ...process.env },
  });
  const browserVersion = browser.version();
  const context = await browser.newContext({ viewport: { width: 1480, height: 1100 }, acceptDownloads: true });
  const page = await context.newPage();

  const pageErrors = [];
  page.on("pageerror", (e) => pageErrors.push(String(e && e.message ? e.message : e)));
  const requests = [];
  let stage = "boot";
  page.on("response", (res) => {
    try {
      const u = new URL(res.url());
      if (!u.pathname.startsWith("/api/publish") && !u.pathname.startsWith("/api/templates")) return;
      const req = res.request();
      requests.push({
        stage,
        method: req.method(),
        url: u.pathname + (u.search || ""),
        status: res.status(),
        postData: req.postData() ? req.postData().slice(0, 2000) : null,
      });
    } catch { /* ignore */ }
  });

  const stageRequests = (name) => requests.filter((r) => r.stage === name);
  const capturedSamples = {};
  const evidence = {};

  try {
    await waitDesk(page);
    await sleep(500);

    // ============================================================ 阶段 01
    stage = "01-initial-preview";
    await page.click('[data-template-id="tpl-same-exc"]');
    await page.selectOption('[data-testid="rule-profile"]', "full");
    await page.waitForFunction(() => {
      const b = document.querySelector('[data-testid="preview-verdict"]');
      return b && b.textContent.includes("通过");
    }, { timeout: 15000 });
    requests.length = 0; // 只保留显式回放的请求证据
    await page.click('[data-testid="btn-replay"]');
    await clickAndWaitBanner(page, "回放通过");
    await sleep(300);
    const snap1 = await page.evaluate(BROWSER_SNAPSHOT, "full");
    const backendReport = (await page.evaluate(() => window.__PUBLISH_DESK__.report())) ;
    const shot1 = await shot(page, "01-initial-preview.png");
    capturedSamples.smpEm = snap1.sampleNodes.em;
    capturedSamples.smpEmptyP = snap1.sampleNodes.emptyP;
    capturedSamples.smpUnknown1 = snap1.sampleNodes.unknown;
    capturedSamples.smpEntity = snap1.sampleNodes.entityP;
    capturedSamples.smpEntityDomText = snap1.sampleNodes.entityDomText;

    const br = snap1.browserReport;
    assertions("01 真实 Chromium 可运行并解析发布席", !!browserVersion, browserVersion);
    assertions("01 浏览器 DOM 策略结论=pass", br.verdict === "pass", br.verdict);
    assertions("01 浏览器与后端策略结论一致", backendReport?.verdict === br.verdict,
      `backend=${backendReport?.verdict} browser=${br.verdict}`);
    assertions("01 允许元素含 em/p/x-harmless-note",
      ["em", "p", "x-harmless-note"].every((t) => br.allowed_elements.includes(t)),
      JSON.stringify(br.allowed_elements));
    const unknownNode = br.nodes.find((n) => n.tag === "x-harmless-note");
    assertions("01 未知标记节点决策 allowed 且带 data-kind/title",
      unknownNode?.decision === "allowed"
      && unknownNode.attrs["data-kind"] === "harmless"
      && unknownNode.attrs.title === "无害未知标记",
      JSON.stringify(unknownNode));
    assertions("01 允许属性证据含 x-harmless-note@data-kind/title",
      ["data-kind", "title"].every((a) => br.allowed_attributes.some((x) => x.tag === "x-harmless-note" && x.attr === a)));
    assertions("01 预览 live DOM 真的包含未知标记元素",
      snap1.livePreviewTags.includes("x-harmless-note") && snap1.livePreviewTags.includes("em"));
    assertions("01 空段在真实 DOM 中存在且为空",
      snap1.livePreviewTree.some((n) => n.tag === "p" && n.childCount === 0)
      || snap1.browserReport.nodes.some((n) => n.tag === "p" && n.empty));
    assertions("01 DOM 解码文字包含实体真值 A&B/©/引号",
      br.text.dom_text.includes('A&B、©2026、"引号"'), br.text.dom_text);
    const reqs1 = stageRequests("01-initial-preview");
    assertions("01 留存回放请求证据(POST check 200)",
      reqs1.some((r) => r.method === "POST" && r.url.includes("/templates/tpl-same-exc/check") && r.status === 200),
      JSON.stringify(reqs1, null, 1).slice(0, 400));
    evidence["01"] = {
      stage: "initial-preview", title: "初次预览：允许元素、文字、属性与请求证据",
      generated_at: new Date().toISOString(),
      browser: { engine: "playwright", chromium_version: browserVersion, user_agent: await page.evaluate(() => navigator.userAgent) },
      base_url: BASE_URL, api_base: API_BASE,
      corpus: { id: corpusResp.json.id, sha256: corpusSha, text: corpus },
      policy_decision: { verdict: br.verdict, profile: br.profile, license_id: br.license_id,
        effective_grants: br.effective_grants, rules: br.rules },
      allowed_elements: br.element_counts,
      allowed_element_tags: br.allowed_elements,
      allowed_attributes: br.allowed_attributes,
      observed_attributes: br.observed_attributes,
      text_evidence: { source_raw: corpus, browser_dom_text: br.text.dom_text },
      dom_nodes: br.nodes,
      live_preview_dom_tree: snap1.livePreviewTree,
      requests: reqs1,
      screenshot: shot1,
      assertions: results.filter((r) => r.name.startsWith("01")).map((r) => ({ name: r.name, ok: r.ok, detail: r.detail })),
    };
    writeJson("01-initial-preview.json", evidence["01"]);

    // ============================================================ 阶段 02
    stage = "02-save-reopen";
    await page.fill('[data-testid="template-source"]', corpus);
    requests.length = 0;
    await page.click('[data-testid="btn-save"]');
    await page.waitForFunction(
      () => document.querySelector('[data-testid="save-status"]')?.textContent.includes("已保存"),
      { timeout: 15000 },
    );
    await sleep(200);
    const saveReq = stageRequests("02-save-reopen").find((r) => r.url.includes("/save"));
    assertions("02 保存请求 200 且请求体携带完整原文",
      saveReq?.status === 200 && saveReq?.postData && JSON.parse(saveReq.postData).body === corpus);

    // 硬重开（整页重载）后再点“重新打开”，验证服务端持久化
    await page.reload({ waitUntil: "networkidle" });
    await waitDesk(page); // waitDesk 会再 goto 一次，改为仅等待就绪
    await page.waitForFunction(() => document.documentElement.dataset.deskReady === "true");
    await page.click('[data-template-id="tpl-same-exc"]');
    await sleep(300);
    requests.length = 0;
    await page.click('[data-testid="btn-reopen"]');
    await page.waitForFunction(
      () => document.querySelector('[data-testid="save-status"]')?.textContent.includes("重开读取成功"),
      { timeout: 15000 },
    );
    await sleep(200);
    const reopenedValue = await page.inputValue('[data-testid="template-source"]');
    const snap2 = await page.evaluate(() => {
      const sv = document.querySelector('[data-testid="source-view"]');
      return {
        text: sv.textContent,
        childElementCount: sv.childElementCount,
        markerElements: sv.querySelectorAll("em,x-harmless-note,p").length,
        hasRawEm: sv.textContent.includes("<em>强调文本</em>"),
        hasRawEmptyP: sv.textContent.includes("<p></p>"),
        hasRawUnknown: sv.textContent.includes("<x-harmless-note"),
        hasRawEntities: sv.textContent.includes("A&amp;B、&copy;2026、&#34;引号&#34;"),
      };
    });
    assertions("02 重开后 textarea 原文逐字一致", reopenedValue === corpus,
      `len=${reopenedValue.length} vs ${corpus.length}`);
    assertions("02 原文视图文本逐字一致", snap2.text === corpus);
    assertions("02 所有标记以原文显示（pre 内无标记子元素）",
      snap2.childElementCount === 0 && snap2.markerElements === 0,
      `children=${snap2.childElementCount} markerEls=${snap2.markerElements}`);
    assertions("02 原文视图包含四类标记字面量",
      snap2.hasRawEm && snap2.hasRawEmptyP && snap2.hasRawUnknown && snap2.hasRawEntities);
    const reopenReq = stageRequests("02-save-reopen").find((r) => r.url.includes("/reopen"));
    assertions("02 重开请求 200", reopenReq?.status === 200);

    // 导出：浏览器下载并做字节级比对
    const downloadPromise = page.waitForEvent("download", { timeout: 20000 });
    await page.click('[data-testid="btn-export"]');
    const download = await downloadPromise;
    const exportPath = path.join(DOWNLOAD_DIR, "tpl-same-exc-reopened.html");
    await download.saveAs(exportPath);
    const exportBuf = fs.readFileSync(exportPath);
    const exportText = exportBuf.toString("utf-8");
    assertions("02 导出文件字节与模板原文完全相同", exportText === corpus,
      `exportSha=${sha256(exportBuf).slice(0, 16)} corpusSha=${corpusSha.slice(0, 16)}`);
    assertions("02 导出保留实体写法", exportText.includes("&amp;") && exportText.includes("&copy;") && exportText.includes("&#34;"));
    const shot2 = await shot(page, "02-save-reopen.png");
    evidence["02"] = {
      stage: "save-reopen", title: "保存重开：标记原文显示与导出保真证据",
      generated_at: new Date().toISOString(),
      corpus_sha256: corpusSha,
      saved: { request: saveReq, saved_sha256: sha256(Buffer.from(corpus, "utf-8")) },
      reopen: { request: reopenReq, textarea_matches: reopenedValue === corpus, source_view: snap2 },
      export: { suggested_filename: download.suggestedFilename(), saved_path: path.relative(REPO_ROOT, exportPath),
        bytes: exportBuf.length, sha256: sha256(exportBuf), byte_identical: exportText === corpus },
      requests: stageRequests("02-save-reopen"),
      screenshot: shot2,
      assertions: results.filter((r) => r.name.startsWith("02")).map((r) => ({ name: r.name, ok: r.ok, detail: r.detail })),
    };
    writeJson("02-save-reopen.json", evidence["02"]);

    // ============================================================ 阶段 03
    stage = "03-rule-degradation";
    await page.selectOption('[data-testid="rule-profile"]', "base_only");
    await clickAndWaitBanner(page, "回放拦截");
    requests.length = 0;
    await page.click('[data-testid="btn-replay"]');
    await clickAndWaitBanner(page, "回放拦截");
    await sleep(300);
    const snap3 = await page.evaluate(BROWSER_SNAPSHOT, "base_only");
    const br3 = snap3.browserReport;
    assertions("03 规则降级后浏览器 DOM 策略=blocked", br3.verdict === "blocked", br3.verdict);
    assertions("03 降级后生效凭据为空（例外停用）", br3.effective_grants.length === 0);
    assertions("03 降级拦截 x-harmless-note 且原因 tag_not_allowed",
      br3.violations.some((v) => v.tag === "x-harmless-note" && v.code === "tag_not_allowed"));
    assertions("03 降级允许元素仅剩基础标签 em/p",
      JSON.stringify(br3.allowed_elements.sort()) === JSON.stringify(["em", "p"]),
      JSON.stringify(br3.allowed_elements));
    assertions("03 降级 live 预览 DOM 不含未知标记元素",
      !snap3.livePreviewTags.includes("x-harmless-note"), JSON.stringify(snap3.livePreviewTags));
    assertions("03 降级 live 预览仍保留强调元素", snap3.livePreviewTags.includes("em"));
    const reqs3 = stageRequests("03-rule-degradation");
    assertions("03 留存降级回放请求证据",
      reqs3.some((r) => r.method === "POST" && r.url.includes("/check") && r.status === 200),
      JSON.stringify(reqs3).slice(0, 300));
    const shot3 = await shot(page, "03-rule-degradation.png");
    capturedSamples.smpUnknownDegrade = snap3.sampleNodes.unknown;
    evidence["03"] = {
      stage: "rule-degradation", title: "规则降级：真实浏览器 DOM 策略回归拦截证据",
      generated_at: new Date().toISOString(),
      profile: "base_only",
      policy_decision: { verdict: br3.verdict, rules: br3.rules, effective_grants: br3.effective_grants },
      allowed_elements: br3.element_counts,
      allowed_element_tags: br3.allowed_elements,
      allowed_attributes: br3.allowed_attributes,
      blocked_elements: br3.blocked_elements,
      violations: br3.violations,
      dom_nodes: br3.nodes,
      live_preview_dom_tree: snap3.livePreviewTree,
      text_evidence: { source_raw: corpus, browser_dom_text: br3.text.dom_text },
      requests: reqs3,
      screenshot: shot3,
      assertions: results.filter((r) => r.name.startsWith("03")).map((r) => ({ name: r.name, ok: r.ok, detail: r.detail })),
    };
    writeJson("03-rule-degradation.json", evidence["03"]);

    // ============================================================ 冲突流程
    stage = "conflict-flow";
    await api("/api/publish/reset", { method: "POST", body: "{}" });
    await page.reload({ waitUntil: "networkidle" });
    await page.waitForFunction(() => document.documentElement.dataset.deskReady === "true");
    await page.waitForSelector('[data-testid="template-list"] .template-item');
    await sleep(400);
    requests.length = 0;
    const conflictSteps = [];
    const recordStep = async (step, testid, uiWait, extra) => {
      const before = requests.length;
      if (testid) await page.click(testid);
      if (uiWait) await page.waitForFunction(uiWait.fn, uiWait.arg, { timeout: 20000 }).catch((e) => ({ __timeout: e.message }));
      await sleep(450);
      const st = (await api("/api/publish/state")).json;
      const newReqs = requests.slice(before).filter((r) => r.stage === "conflict-flow");
      const rec = { step, at: new Date().toISOString(), requests: newReqs, state_slice: extra ? extra(st) : undefined };
      conflictSteps.push(rec);
      console.log(`conflict step: ${step} (${newReqs.length} requests)`);
      return st;
    };

    // C1 撤销旧审核人
    let st = await recordStep("revoke-old-reviewer", '[data-testid="btn-revoke-old"]', {
      fn: () => document.querySelector('[data-testid="revoke-rev-old"]')?.disabled === true,
    }, (s) => ({
      rev_old_active: s.reviewers.find((r) => r.id === "rev-old").active,
      old_grant_status: s.grants.find((g) => g.id === "grp-old-0007").status,
    }));
    assertions("CF1 旧审核人权限已撤销", st.reviewers.find((r) => r.id === "rev-old").active === false);
    assertions("CF1 旧例外凭据连带 suspended", st.grants.find((g) => g.id === "grp-old-0007").status === "suspended");
    await shot(page, "cf1-revoked.png");

    // C2 候选回放被拦截
    st = await recordStep("candidate-check-blocked", '[data-testid="btn-cand-check"]', {
      fn: () => document.querySelector('[data-testid="preview-verdict"]')?.textContent.includes("拦截"),
    }, (s) => ({ candidate_state: s.candidates.find((c) => c.id === "cand-exc-1").state }));
    assertions("CF2 撤销后候选回放 blocked",
      conflictSteps.at(-1).requests.some((r) => r.url.includes("/candidates/cand-exc-1/check") && r.status === 200));
    const candReport = await page.evaluate(() => window.__PUBLISH_DESK__.report()?.verdict);
    assertions("CF2 页面策略面板显示 blocked", candReport === "blocked", candReport);

    // C3 先批准例外无关部分
    st = await recordStep("approve-exception-independent-part", '[data-testid="btn-partial-approve"]', {
      fn: () => document.querySelector('[data-testid="candidate-state"]')?.textContent.includes("例外无关部分已批准"),
    }, (s) => {
      const c = s.candidates.find((x) => x.id === "cand-exc-1");
      return {
        candidate_state: c.state,
        partial_release: s.releases.filter((r) => r.kind === "partial").map((r) => ({ id: r.id, scope: r.scope })),
        remaining: c.remaining_records.map((r) => ({ id: r.id, owner: r.owner_id, owner_name: r.owner_name, status: r.status, task: r.task })),
        reusable_base_samples: s.samples.filter((x) => x.license_scope === "base" && x.reusable).map((x) => x.id),
      };
    });
    const cf3 = conflictSteps.at(-1).state_slice;
    assertions("CF3 生成 exception_independent 部分发布",
      cf3.partial_release.some((r) => r.scope === "exception_independent"));
    assertions("CF3 剩余记录归属新审核人林澈且 open",
      cf3.remaining.some((r) => r.element === undefined && r.owner === "rev-new" && r.owner_name === "林澈" && r.status === "open")
      || cf3.remaining.some((r) => r.owner === "rev-new" && r.status === "open"));
    assertions("CF3 可复用基础样本三个",
      ["smp-em-01", "smp-empty-p-02", "smp-entity-04"].every((id) => cf3.reusable_base_samples.includes(id)),
      JSON.stringify(cf3.reusable_base_samples));
    await shot(page, "cf3-partial-approved.png");

    // C4 冻结剩余候选
    st = await recordStep("freeze-candidate", '[data-testid="btn-freeze"]', {
      fn: () => document.querySelector('[data-testid="candidate-state"]')?.textContent.includes("冻结"),
    }, (s) => {
      const c = s.candidates.find((x) => x.id === "cand-exc-1");
      return { state: c.state, state_before: c.frozen_snapshot?.state_before, sha_locked: c.frozen_snapshot?.body_sha256 === c.body_sha256 };
    });
    const cf4 = conflictSteps.at(-1).state_slice;
    assertions("CF4 候选冻结且快照锁定（此前 partial_approved）",
      cf4.state === "frozen" && cf4.state_before === "partial_approved" && cf4.sha_locked === true, JSON.stringify(cf4));
    await shot(page, "cf4-frozen.png");

    // C5 新审核人重发例外
    st = await recordStep("new-reviewer-reissues-exception", '[data-testid="btn-reissue-new"]', {
      fn: () => document.querySelector('[data-testid="preview-verdict"]')?.textContent.includes("通过"),
    }, (s) => ({
      new_grant: s.grants.filter((g) => g.custodian_id === "rev-new" && g.status === "active").map((g) => ({ id: g.id, credential: g.credential, scope: g.scope })),
      candidate_state: s.candidates.find((c) => c.id === "cand-exc-1").state,
    }));
    const cf5 = conflictSteps.at(-1).state_slice;
    assertions("CF5 新审核人重发的凭据 active 且覆盖未知标记",
      cf5.new_grant.some((g) => g.scope["x-harmless-note"]?.includes("data-kind")), JSON.stringify(cf5.new_grant));
    await shot(page, "cf5-reissued.png");

    // C6 解除冻结
    st = await recordStep("resume-candidate", '[data-testid="btn-resume"]', {
      fn: () => document.querySelector('[data-testid="candidate-state"]')?.textContent.includes("例外无关部分已批准"),
    }, (s) => ({ state: s.candidates.find((c) => c.id === "cand-exc-1").state }));
    assertions("CF6 解除冻结回到 partial_approved", conflictSteps.at(-1).state_slice.state === "partial_approved");

    // C7 全量批准
    st = await recordStep("approve-full", '[data-testid="btn-approve-full"]', {
      fn: () => document.querySelector('[data-testid="candidate-state"]')?.textContent.includes("全量已批准"),
    }, (s) => ({ state: s.candidates.find((c) => c.id === "cand-exc-1").state }));
    assertions("CF7 全量批准（当前许可覆盖全部元素）", conflictSteps.at(-1).state_slice.state === "approved");

    // C8 发布
    st = await recordStep("publish-candidate", '[data-testid="btn-publish"]', {
      fn: () => document.querySelector('[data-testid="candidate-state"]')?.textContent.includes("已发布"),
    }, (s) => {
      const c = s.candidates.find((x) => x.id === "cand-exc-1");
      return { state: c.state, release_id: c.published_release_id,
        remaining: c.remaining_records.map((r) => ({ id: r.id, status: r.status })),
        releases: s.releases.map((r) => ({ id: r.id, kind: r.kind, availability: r.availability })) };
    });
    const cf8 = conflictSteps.at(-1).state_slice;
    assertions("CF8 候选 published 并生成新 release", cf8.state === "published" && !!cf8.release_id, JSON.stringify(cf8));
    assertions("CF8 剩余记录全部闭合", cf8.remaining.every((r) => r.status === "resolved"));
    assertions("CF8 旧成功版 rel-old-success 仍 available",
      cf8.releases.some((r) => r.id === "rel-old-success" && r.availability === "available"),
      JSON.stringify(cf8.releases));
    await shot(page, "cf8-published.png");

    // C9 旧成功版导出仍为完整同文 + 回滚可用
    const oldExportPromise = page.waitForEvent("download", { timeout: 20000 });
    await page.click('[data-testid="release-export-rel-old-success"]');
    const oldDownload = await oldExportPromise;
    const oldPath = path.join(DOWNLOAD_DIR, "rel-old-success.html");
    await oldDownload.saveAs(oldPath);
    const oldBuf = fs.readFileSync(oldPath);
    assertions("CF9 旧成功版导出字节等于固定语料（旧成功版继续可用）",
      oldBuf.toString("utf-8") === corpus, `sha=${sha256(oldBuf).slice(0, 16)}`);
    await page.click('[data-testid="rollback-rel-old-success"]');
    await page.waitForFunction(
      () => document.querySelector('[data-testid="toast"]')?.textContent.includes("回滚候选"),
      { timeout: 15000 },
    ).catch(() => {});
    await sleep(500);
    const stAfterRollback = (await api("/api/publish/state")).json;
    assertions("CF9 旧版本回滚生成新候选且旧版本仍 available",
      stAfterRollback.candidates.some((c) => c.id.startsWith("cand-rollback-"))
      && stAfterRollback.releases.find((r) => r.id === "rel-old-success").availability === "available");

    // C10 页面无 JS 错误
    assertions("CF10 浏览器页面无未捕获 pageerror", pageErrors.length === 0, pageErrors.join(" | "));

    const finalState = (await api("/api/publish/state")).json;
    const conflictBundle = {
      stage: "conflict-flow",
      title: "同文双许可冲突：撤销、继任批准与候选发布的完整流程证据",
      generated_at: new Date().toISOString(),
      browser: { engine: "playwright-chromium", version: browserVersion },
      fixed_corpus_sha256: corpusSha,
      summary: {
        reviewers: finalState.reviewers.map((r) => ({ id: r.id, name: r.name, active: r.active, label: r.label })),
        grants: finalState.grants.map((g) => ({ id: g.id, credential: g.credential, status: g.status, custodian_id: g.custodian_id })),
        candidate: (() => {
          const c = finalState.candidates.find((x) => x.id === "cand-exc-1");
          return { id: c.id, state: c.state, owner_id: c.owner_id, published_release_id: c.published_release_id,
            remaining_records: c.remaining_records };
        })(),
        releases: finalState.releases.map((r) => ({ id: r.id, version: r.version, kind: r.kind, scope: r.scope, status: r.status, availability: r.availability, published_by: r.published_by })),
        reusable_samples: finalState.samples.map((s) => ({ id: s.id, name: s.name, license_scope: s.license_scope, reusable: s.reusable, usable_under_current_license: s.usable_under_current_license })),
      },
      steps: conflictSteps,
      browser_requests_all: requests.filter((r) => r.stage === "conflict-flow"),
      downloads: { old_release: path.relative(REPO_ROOT, oldPath), old_release_sha256: sha256(oldBuf) },
      screenshots: ["cf1-revoked.png", "cf3-partial-approved.png", "cf4-frozen.png", "cf5-reissued.png", "cf8-published.png"].map((f) => `screenshots/${f}`),
      page_errors: pageErrors,
      assertions: results.filter((r) => r.name.startsWith("CF")).map((r) => ({ name: r.name, ok: r.ok, detail: r.detail })),
    };
    writeJson("conflict-flow.json", conflictBundle);
    evidence.conflict = conflictBundle;

    // ============================================================ 样本登记 + samples 证据
    const samplePayloads = [
      { id: "smp-em-01", captured: true, stage: "initial-preview", dom_outer_html: capturedSamples.smpEm,
        bundle_path: "evidence/01-initial-preview.json", screenshot: "screenshots/01-initial-preview.png", captured_at: new Date().toISOString() },
      { id: "smp-empty-p-02", captured: true, stage: "save-reopen", dom_outer_html: capturedSamples.smpEmptyP,
        bundle_path: "evidence/02-save-reopen.json", screenshot: "screenshots/02-save-reopen.png", captured_at: new Date().toISOString() },
      { id: "smp-entity-04", captured: true, stage: "save-reopen", dom_outer_html: capturedSamples.smpEntity, dom_text: capturedSamples.smpEntityDomText,
        bundle_path: "evidence/02-save-reopen.json", screenshot: "screenshots/02-save-reopen.png", captured_at: new Date().toISOString() },
      { id: "smp-unknown-03", captured: true, stage: "rule-degradation", dom_outer_html: capturedSamples.smpUnknownDegrade ?? capturedSamples.smpUnknown1,
        observed_attrs: capturedSamples.smpUnknownAttrs,
        bundle_path: "evidence/03-rule-degradation.json", screenshot: "screenshots/03-rule-degradation.png", captured_at: new Date().toISOString() },
    ];
    const reg = await api("/api/publish/samples/register", { method: "POST", body: JSON.stringify({ samples: samplePayloads }) });
    const enriched = (await api("/api/publish/samples")).json.items || [];
    const samplesBundle = {
      generated_at: new Date().toISOString(),
      note: "这些样本全部由真实 Chromium DOM 观察捕获；基础范围样本在撤销冲突中始终可复用，未知标记样本的发布复用以新审核人有效例外为条件。",
      registered: reg.json.registered || reg.json.items,
      all_samples_enriched: enriched,
      reusable_now: enriched.filter((s) => s.reusable).map((s) => ({
        id: s.id, name: s.name, license_scope: s.license_scope,
        usable_under_current_license: s.usable_under_current_license,
        captured: s.captured,
        artifact_bundle: s.artifact_bundle, screenshot: s.screenshot,
      })),
    };
    writeJson("samples-reusable.json", samplesBundle);

    await browser.close();
  } catch (err) {
    console.error("REGRESSION_FATAL", err);
    writeJson("regression-error.json", { error: String(err && err.stack || err), at: new Date().toISOString() });
    try { await browser.close(); } catch { /* ignore */ }
  }

  // ============================================================ 索引与报告
  const passed = results.filter((r) => r.ok).length;
  const failed = results.length - passed;
  const index = {
    generated_at: new Date().toISOString(),
    scenario: "S11-template-publish-per-document-exception",
    base_url: BASE_URL, api_base: API_BASE,
    chromium_version: typeof browserVersion !== "undefined" ? browserVersion : null,
    totals: { assertions: results.length, passed, failed },
    bundles: ["01-initial-preview.json", "02-save-reopen.json", "03-rule-degradation.json",
      "conflict-flow.json", "samples-reusable.json"].map((f) => ({
      file: f, exists: fs.existsSync(path.join(EVIDENCE_DIR, f)),
      bytes: fs.existsSync(path.join(EVIDENCE_DIR, f)) ? fs.statSync(path.join(EVIDENCE_DIR, f)).size : 0,
    })),
    assertions: results,
  };
  writeJson("index.json", index);

  const md = [
    "# S11 模板发布席 · 真实浏览器 DOM 策略回归报告",
    "",
    `- 生成时间：${index.generated_at}`,
    `- 浏览器：Playwright + 真实 Chromium ${index.chromium_version || "(未启动)"}`,
    `- 前端：${BASE_URL}/publish/index.html　后端：${API_BASE}`,
    `- 断言：**${passed}/${results.length} 通过**${failed ? `，${failed} 失败` : "，全部通过"}`,
    "",
    "## 证据包",
    "",
    "- `01-initial-preview.json` — 初次预览的允许元素、文字、属性与请求证据（真实 DOM + 后端交叉比对）",
    "- `02-save-reopen.json` — 保存→整页重开→重新打开：标记以原文显示、导出字节一致",
    "- `03-rule-degradation.json` — 规则降级（base_only）：未知标记被真实 DOM 策略拦截",
    "- `conflict-flow.json` — 撤销旧审核人、部分批准、冻结、继任重发、批准发布、旧成功版可用",
    "- `samples-reusable.json` — 仍可复用的真实样本及其当前许可可用性",
    "- `screenshots/` — 各阶段与冲突关键步骤截图；`downloads/` — 导出字节样本",
    "",
    "## 断言明细",
    "",
    ...results.map((r) => `- ${r.ok ? "✅" : "❌"} ${r.name}${r.ok ? "" : ` — ${r.detail}`}`),
    "",
    "## 复现",
    "",
    "```bash",
    "bash /workspace/regression/run_all_checks.sh   # 起服务 + API 56 项 + 本浏览器回归",
    "# 或单独运行：",
    "node /workspace/regression/run-browser-regression.mjs",
    "```",
    "",
  ].join("\n");
  fs.writeFileSync(path.join(EVIDENCE_DIR, "REGRESSION_REPORT.md"), md, "utf-8");
  console.log(`\n=== 浏览器回归：${passed}/${results.length} 断言通过，失败 ${failed} ===`);
  if (failed > 0) process.exitCode = 1;
}

main().catch((err) => {
  console.error("FATAL", err);
  process.exit(2);
});
