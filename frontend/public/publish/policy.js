/*
 * 模板发布席 · 浏览器真实 DOM 策略核心（与后端 app/publishing/policy.py 同规则）。
 *
 * 本文件是“发布端真实浏览器 DOM 策略回归”的被测核心之一：
 *  - 页面 app.js 用它在真实 document / DOMParser 生成的 DOM 上回放许可；
 *  - Playwright 回归在 Chromium 页面内直接调用 window.PublishPolicy，
 *    对 DOMParser 解析固定语料得到的真实 DOM 树取证，并与后端结论交叉比对。
 *
 * 规则来源是后端 /api/publish/state 下发的许可表与凭据状态，
 * 这里不内置任何“全局放行未知标签”的逻辑。
 */
(function () {
  "use strict";

  const VOID_TAGS = new Set([
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
  ]);

  /**
   * 汇总生效规则。
   * @param {object} license 许可记录（allowed 或 base_allowed + exception_scope）
   * @param {Array} grants 作用于当前模板的凭据（可带 _custodian 保管人状态）
   * @param {"full"|"base_only"} profile 规则档位；base_only 为规则降级
   */
  function buildRules(license, grants, profile) {
    const rules = new Map();
    const base = license.base_allowed || license.allowed || {};
    for (const [tag, attrs] of Object.entries(base)) {
      rules.set(String(tag).toLowerCase(), new Set(attrs || []));
    }

    const effectiveGrants = [];
    if (profile !== "base_only" && license.exception_scope) {
      for (const grant of grants || []) {
        if (grant.status !== "active") continue;
        const custodian = grant._custodian;
        if (custodian && custodian.active === false) continue;
        for (const [tag, attrs] of Object.entries(grant.scope || {})) {
          const key = String(tag).toLowerCase();
          if (!rules.has(key)) rules.set(key, new Set());
          for (const attr of attrs || []) rules.get(key).add(String(attr).toLowerCase());
        }
        effectiveGrants.push({
          id: grant.id,
          credential: grant.credential,
          template_id: grant.template_id,
          custodian_id: grant.custodian_id,
          scope: grant.scope || {},
        });
      }
    }

    const rulesObject = {};
    for (const [tag, attrs] of rules) rulesObject[tag] = [...attrs].sort();
    return { rules, rulesObject, effectiveGrants };
  }

  function elementPath(el) {
    if (!el || el.nodeType !== 1) return "";
    const tag = el.tagName.toLowerCase();
    const parent = el.parentElement;
    if (!parent || parent === el.ownerDocument.body || parent === el.ownerDocument.documentElement) {
      const same = [...(parent ? parent.children : [])].filter(
        (c) => c.nodeType === 1 && c.tagName.toLowerCase() === tag,
      );
      return `/${tag}[${same.indexOf(el) + 1 || 1}]`;
    }
    const same = [...parent.children].filter(
      (c) => c.nodeType === 1 && c.tagName.toLowerCase() === tag,
    );
    return `${elementPath(parent)}/${tag}[${same.indexOf(el) + 1 || 1}]`;
  }

  /**
   * 对一棵真实 DOM（DOMParser 文档或页面容器）执行策略，返回与后端同构的报告。
   * @param {Document|Element} root 文档或元素；片段按其 body/自身子节点遍历
   */
  function inspectDom(root, license, grants, profile) {
    const { rules, rulesObject, effectiveGrants } = buildRules(license, grants, profile);
    // 传入 DOMParser 文档时只遍历其 body（片段解析结果挂在 body 下）；
    // 传入页面容器元素时直接遍历它的子节点。
    const scopeRoot = root.nodeType === 9 /* Node.DOCUMENT_NODE */ ? root.body : root;

    const nodes = [];
    const violations = [];
    const allowedElements = {};
    const blockedElements = [];
    const allowedAttributes = [];
    const observedAttributes = [];
    const textParts = [];

    function walkText(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        textParts.push(node.nodeValue || "");
      }
      for (const child of node.childNodes) walkText(child);
    }

    function walk(el, inheritedAllowed) {
      if (el.nodeType !== Node.ELEMENT_NODE) {
        if (el.nodeType === Node.TEXT_NODE) textParts.push(el.nodeValue || "");
        return;
      }
      const tag = el.tagName.toLowerCase();
      const path = elementPath(el);
      const tagAllowed = rules.has(tag);
      const decisionAllowed = tagAllowed && inheritedAllowed;
      const reasons = [];

      if (!tagAllowed) {
        reasons.push("tag_not_allowed");
        violations.push({
          code: "tag_not_allowed", path, tag,
          message: `元素 <${tag}> 未被当前许可（${license.id} / ${profile}）覆盖`,
        });
        blockedElements.push({ tag, path, reasons });
      } else if (!inheritedAllowed) {
        reasons.push("ancestor_blocked");
      }

      const attrs = {};
      for (const attrName of el.getAttributeNames()) {
        const value = el.getAttribute(attrName) || "";
        attrs[attrName] = value;
        observedAttributes.push({ tag, attr: attrName, value, path });
        if (decisionAllowed && rules.get(tag).has(attrName.toLowerCase())) {
          allowedAttributes.push({ tag, attr: attrName, value, path });
        } else {
          const code = tagAllowed ? "attribute_not_allowed" : "attribute_on_blocked_element";
          violations.push({
            code, path, tag, attr: attrName,
            message: `属性 ${tag}@${attrName} 不在当前许可的属性白名单内`,
          });
        }
      }

      const fullText = el.textContent || "";
      if (decisionAllowed) allowedElements[tag] = (allowedElements[tag] || 0) + 1;

      nodes.push({
        path, tag, kind: "element", attrs,
        allowed_attrs: rules.get(tag) ? [...rules.get(tag)].sort() : [],
        text: fullText,
        text_length: fullText.length,
        empty: el.children.length === 0 && (el.textContent || "") === "",
        decision: decisionAllowed ? "allowed" : "blocked",
        reasons,
      });

      for (const child of el.childNodes) {
        if (child.nodeType === Node.ELEMENT_NODE) walk(child, decisionAllowed);
        else if (child.nodeType === Node.TEXT_NODE) textParts.push(child.nodeValue || "");
      }
    }

    for (const child of scopeRoot.childNodes) walk(child, true);

    return {
      verdict: violations.length === 0 ? "pass" : "blocked",
      profile,
      license_id: license.id,
      license_name: license.name,
      effective_grants: effectiveGrants,
      rules: rulesObject,
      nodes,
      allowed_elements: Object.keys(allowedElements).sort(),
      element_counts: allowedElements,
      allowed_attributes: allowedAttributes,
      observed_attributes: observedAttributes,
      blocked_elements: blockedElements,
      violations,
      text: { dom_text: textParts.join(""), dom_text_entities_decoded: true },
      checked_at: new Date().toISOString(),
      engine: "browser-dom",
      user_agent: typeof navigator !== "undefined" ? navigator.userAgent : "",
    };
  }

  /** 用浏览器 DOMParser 把模板原文解析成真实 DOM 后回放。 */
  function evaluateSource(source, license, grants, profile) {
    const doc = new DOMParser().parseFromString(source || "", "text/html");
    const report = inspectDom(doc, license, grants, profile);
    report.text.raw = source;
    return report;
  }

  /**
   * 把策略允许的节点克隆进页面上的真实容器（live DOM）。
   * 被拦截元素的整棵子树不进入预览 DOM —— 与发布闸门一致。
   */
  function renderSafe(container, source, license, grants, profile) {
    const doc = new DOMParser().parseFromString(source || "", "text/html");
    const { rules } = buildRules(license, grants, profile);
    container.replaceChildren();

    function cloneAllowed(node) {
      if (node.nodeType === Node.TEXT_NODE) {
        return document.createTextNode(node.nodeValue || "");
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return null;
      const tag = node.tagName.toLowerCase();
      if (!rules.has(tag)) return null;
      const clone = document.createElement(tag);
      for (const attrName of node.getAttributeNames()) {
        if (rules.get(tag).has(attrName.toLowerCase())) {
          clone.setAttribute(attrName, node.getAttribute(attrName));
        }
      }
      for (const child of node.childNodes) {
        const cloned = cloneAllowed(child);
        if (cloned) clone.appendChild(cloned);
      }
      return clone;
    }

    for (const child of doc.body.childNodes) {
      const cloned = cloneAllowed(child);
      if (cloned) container.appendChild(cloned);
    }
    return container;
  }

  window.PublishPolicy = {
    VOID_TAGS,
    buildRules,
    inspectDom,
    evaluateSource,
    renderSafe,
    elementPath,
  };
})();
