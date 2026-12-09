#!/usr/bin/env python3
"""S11 模板发布席 · API 流程验收（仅用 Python 标准库，针对已运行的后端）。

用法：
    python3 api-workflow-check.py [BASE_URL]

默认 BASE_URL=http://127.0.0.1:8000。
它会先 POST /api/publish/reset 回到标准冲突现场，然后逐步校验任务要求的全部
行为：固定语料保真、同文双许可差异、单份例外回放、规则降级、撤销连带失效、
冻结快照、例外无关部分批准、剩余记录归属、可复用样本、继任重发、全量发布、
旧成功版继续可用与回滚。任何断言失败都会以非零退出码结束。
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail and not cond else ""))


def request(method: str, path: str, payload=None, raw: bool = False):
    url = BASE + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
            status = resp.status
            ctype = resp.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
        ctype = exc.headers.get("content-type", "") if exc.headers else ""
    if raw:
        return status, body, dict(ctype=ctype)
    if "application/json" in ctype:
        return status, json.loads(body.decode("utf-8")), {}
    return status, body.decode("utf-8"), {}


def post(path, payload=None):
    return request("POST", path, payload or {})[1]


def get(path):
    return request("GET", path)[1]


def main() -> int:
    # 0. 健康与重置
    status, health, _ = request("GET", "/api/health")
    check("后端健康检查 200", status == 200 and health.get("ok") is True)
    reset = post("/api/publish/reset")
    check("场景重置成功", reset.get("ok") is True)
    state = reset["state"]

    # 1. 固定语料：四类构造齐全且内容确定
    corpus = get("/api/publish/corpus")
    body = corpus["text"]
    expect_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    check("语料 sha 自洽", corpus["sha256"] == expect_sha)
    for marker, label in [
        ("<em>强调文本</em>", "强调"),
        ("<p></p>", "空段"),
        ('<x-harmless-note data-kind="harmless" title="无害未知标记">无害未知元素</x-harmless-note>', "无害未知标记"),
        ("A&amp;B、&copy;2026、&#34;引号&#34;", "实体文本"),
    ]:
        check(f"固定语料含{label}", marker in body, marker[:40])
    check("语料不含脚本/事件属性等额外构造", "<script" not in body.lower() and "onerror" not in body.lower())

    # 2. 两份同文模板 + 不同许可
    tpls = get("/api/publish/templates")["items"]
    by_id = {t["id"]: t for t in tpls}
    check("存在 tpl-same-base 与 tpl-same-exc", all(k in by_id for k in ("tpl-same-base", "tpl-same-exc")))
    check("两份模板正文逐字相同", by_id["tpl-same-base"]["body"] == by_id["tpl-same-exc"]["body"] == body)
    check("两份模板许可不同", by_id["tpl-same-base"]["license_id"] == "lic-base"
          and by_id["tpl-same-exc"]["license_id"] == "lic-exc")

    # 3. 导出保留相同文字（字节级）
    status, exported, _ = request("GET", "/api/publish/templates/tpl-same-exc/export", raw=True)
    check("模板导出 200 且字节等于原文", status == 200 and exported.decode("utf-8") == body,
          f"status={status} len={len(exported)}")

    # 4. 保存 → 重开原文保真（保存同样的语料，再通过 reopen 读取）
    saved = post("/api/publish/templates/tpl-editor/save", {"body": body, "actor": "admin"})
    check("保存接口 ok 且返回 sha", saved.get("ok") and saved["body_sha256"] == expect_sha)
    reopened = get("/api/publish/templates/tpl-editor/reopen")
    check("重开正文与保存原文完全一致", reopened["body"] == body)
    check("重开标记摘要全部为原文检出", all(m["as_text"] for m in reopened["marker_summary"]))

    # 5. 初次回放：例外模板凭旧凭据通过；标准模板拦截未知标记
    exc_full = post("/api/publish/templates/tpl-same-exc/check", {"profile": "full"})["report"]
    check("例外模板 full 回放 pass（旧凭据有效）", exc_full["verdict"] == "pass",
          json.dumps(exc_full["violations"], ensure_ascii=False)[:300])
    check("pass 报告允许 em/p/x-harmless-note",
          {"em", "p", "x-harmless-note"} <= set(exc_full["allowed_elements"]))
    check("pass 报告记录未知标记两个属性",
          {a["attr"] for a in exc_full["allowed_attributes"] if a["tag"] == "x-harmless-note"}
          == {"data-kind", "title"})
    check("DOM 解码文本含真实字符 A&B、©、引号",
          'A&B、©2026、"引号"' in exc_full["text"]["dom_text"])

    base_full = post("/api/publish/templates/tpl-same-base/check", {"profile": "full"})["report"]
    check("标准模板同文回放 blocked", base_full["verdict"] == "blocked")
    check("标准模板拦截 x-harmless-note",
          any(b["tag"] == "x-harmless-note" for b in base_full["blocked_elements"]))

    # 6. 规则降级：例外模板切换 base_only 后拦截
    degrade = post("/api/publish/templates/tpl-same-exc/check", {"profile": "base_only"})["report"]
    check("规则降级后 blocked", degrade["verdict"] == "blocked")
    check("降级后生效凭据为空", degrade["effective_grants"] == [])
    check("降级安全片段剔除未知标记", "x-harmless-note" not in degrade["safe_fragment"])
    check("降级安全片段保留强调与实体文字",
          "<em>强调文本</em>" in degrade["safe_fragment"] and "A&amp;B" in degrade["safe_fragment"]
          or "A&B" in degrade["safe_fragment"])

    # 7. 冲突：撤销旧审核人 → 凭据连带失效 → 候选回放拦截
    rev = post("/api/publish/reviewers/rev-old/revoke", {"actor": "admin", "reason": "验收：候选切换期撤销"})
    check("撤销旧审核人 changed", rev.get("changed") is True and rev["reviewer"]["active"] is False)
    check("旧凭据 grp-old-0007 被连带停用", "grp-old-0007" in rev["suspended_grants"])
    state2 = get("/api/publish/state")
    old_grant = next(g for g in state2["grants"] if g["id"] == "grp-old-0007")
    check("旧凭据状态 suspended", old_grant["status"] == "suspended")
    cand_check = post("/api/publish/candidates/cand-exc-1/check", {"profile": "full"})["report"]
    check("撤销后候选 full 回放 blocked", cand_check["verdict"] == "blocked")
    check("撤销后无生效例外凭据", cand_check["effective_grants"] == [])
    check("拦截原因包含未知元素", any(v["tag"] == "x-harmless-note" for v in cand_check["violations"]))

    # 8. 先批准例外无关部分（候选此时为 blocked，部分批准只要求基础子集干净）
    partial = post("/api/publish/candidates/cand-exc-1/approve-partial", {"actor": "admin"})
    check("部分批准 ok", partial.get("ok") is True, partial.get("message", ""))
    prel = partial["release"]
    check("生成 partial 发布且 scope=exception_independent",
          prel["kind"] == "partial" and prel["scope"] == "exception_independent")
    check("部分发布产物不含未知标记", "x-harmless-note" not in prel["body"])
    check("部分发布产物保留强调", "<em>强调文本</em>" in prel["body"])
    rem = partial["remaining_records"]
    check("剩余记录存在且负责人为新审核人林澈(rev-new)",
          any(r["element"] == "x-harmless-note" and r["owner_id"] == "rev-new" and r["status"] == "open" for r in rem),
          json.dumps(rem, ensure_ascii=False)[:200])
    check("返回的负责人对象是 rev-new", (partial.get("owner") or {}).get("id") == "rev-new")
    reusable_ids = {s["id"] for s in partial["reusable_samples"]}
    check("仍可复用样本只含基础范围真实样本(smp-em-01/smp-empty-p-02/smp-entity-04)",
          {"smp-em-01", "smp-empty-p-02", "smp-entity-04"} <= reusable_ids
          and "smp-unknown-03" not in reusable_ids, str(reusable_ids))

    # 9. 冻结剩余候选，快照锁定（state_before 应为 partial_approved）
    frozen_resp = post("/api/publish/candidates/cand-exc-1/freeze", {"reason": "验收冻结"})
    frozen = frozen_resp["candidate"]
    check("候选进入 frozen", frozen["state"] == "frozen")
    check("冻结快照 sha 与正文一致",
          frozen["frozen_snapshot"]["body_sha256"] == frozen["body_sha256"] == expect_sha)
    check("冻结前状态被记录为 partial_approved",
          frozen["frozen_snapshot"]["state_before"] == "partial_approved")

    # 10. 新审核人重发例外
    reissue = post("/api/publish/grants/reissue",
                   {"template_id": "tpl-same-exc", "reviewer_id": "rev-new", "actor": "rev-new"})
    ng = reissue["grant"]
    check("新凭据 active 且保管人 rev-new", ng["status"] == "active" and ng["custodian_id"] == "rev-new")
    check("新凭据覆盖未知标记属性", ng["scope"].get("x-harmless-note") == ["data-kind", "title"])
    # 已撤销的旧审核人不能签发
    status, blocked_issue, _ = request("POST", "/api/publish/grants",
                                      {"template_id": "tpl-same-exc", "reviewer_id": "rev-old"})
    check("已撤销审核人签发被拒(403)", status == 403, f"status={status}")

    # 11. 解除冻结 → 全量批准 → 发布
    resumed = post("/api/publish/candidates/cand-exc-1/resume", {})["candidate"]
    check("解除冻结回到 partial_approved", resumed["state"] == "partial_approved", resumed["state"])
    approve = post("/api/publish/candidates/cand-exc-1/approve", {"actor": "rev-new"})
    check("全量批准 ok", approve.get("ok") is True, approve.get("message", ""))
    pub = post("/api/publish/candidates/cand-exc-1/publish", {"actor": "admin"})
    check("发布 ok 并生成新 release", pub.get("ok") is True and pub["release"]["id"].startswith("rel-new-"))
    check("新发布凭据是继任新凭据", pub["release"]["license_snapshot"]["credential"] == ng["credential"])
    final_c = pub["candidate"]
    check("候选状态 published", final_c["state"] == "published")
    check("剩余记录全部闭合", all(r["status"] == "resolved" for r in final_c["remaining_records"]))

    # 12. 旧成功版继续可用、可导出、可回滚
    rels = get("/api/publish/releases")["items"]
    old = next((r for r in rels if r["id"] == "rel-old-success"), None)
    check("旧成功版 rel-old-success 仍在列表", old is not None)
    check("旧成功版 availability=available 且未被删除", old and old["availability"] == "available" and old["status"] == "published")
    status, old_bytes, _ = request("GET", "/api/publish/releases/rel-old-success/export", raw=True)
    check("旧成功版导出 200 且保留完整同文正文", status == 200 and old_bytes.decode("utf-8") == body)
    rb = post("/api/publish/releases/rel-old-success/rollback", {"actor": "admin"})
    check("旧版本回滚生成新候选且旧版本仍可用",
          rb.get("ok") and rb["candidate"]["id"].startswith("cand-rollback-")
          and rb["release"]["availability"] == "available")

    # 13. 样本当前可用性随许可恢复
    samples = get("/api/publish/samples")["items"]
    unknown = next(s for s in samples if s["id"] == "smp-unknown-03")
    check("例外样本在新凭据生效后当前许可下可复用", unknown["usable_under_current_license"] is True)

    # 14. 请求日志有证据
    log = get("/api/publish/request-log?limit=50")["items"]
    paths = {e["path"] for e in log}
    check("请求证据日志记录了关键接口",
          "/api/publish/templates/tpl-same-exc/check" in paths
          and "/api/publish/candidates/cand-exc-1/publish" in paths
          and "/api/publish/reviewers/rev-old/revoke" in paths,
          str(sorted(paths))[:300])

    failed = [c for c in CHECKS if not c[1]]
    print(f"\n=== API 流程验收：{len(CHECKS) - len(failed)}/{len(CHECKS)} 通过 ===")
    if failed:
        print("失败项：")
        for name, _, detail in failed:
            print(f"  - {name} {detail}")
        return 1
    print("全部通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
