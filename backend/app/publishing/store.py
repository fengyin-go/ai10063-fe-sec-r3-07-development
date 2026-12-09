"""模板发布席领域存储与状态流转（JSON 持久化 + 进程内锁）。

种子即任务描述的冲突现场：

* 两份正文完全相同的模板 ``tpl-same-base`` / ``tpl-same-exc``，绑定不同格式许可；
* 例外模板的单份例外凭据 ``grp-old-0007`` 由旧审核人 ``rev-old`` 保管，
  候选发布 ``cand-exc-1`` 处于 ``awaiting_switch``（尚待切换）；
* 新审核人 ``rev-new`` 名下有一条正在重发的例外凭据草稿 ``grp-new-draft``；
* 旧成功版 ``rel-old-success``（v1.2.0）始终保留、可导出、可回滚；
* 剩余记录 ``rem-exc-1`` 明确归属新审核人。

所有状态流转都在这里完成，路由层只做 HTTP 编解码。
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.publishing.corpus import CORPUS_HTML, corpus_sha256
from app.publishing.policy import (
    PROFILE_BASE_ONLY,
    PROFILE_FULL,
    evaluate_source,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
RUNTIME_DIR = Path(os.environ.get("PUBLISH_RUNTIME_DIR", BACKEND_DIR / "runtime" / "publishing"))
STATE_PATH = Path(os.environ.get("PUBLISH_STATE", RUNTIME_DIR / "state.json"))
REQUEST_LOG_PATH = Path(
    os.environ.get("PUBLISH_REQUEST_LOG", BACKEND_DIR / "runtime" / "publish-requests.jsonl")
)
EVIDENCE_DIR = Path(os.environ.get("PUBLISH_EVIDENCE_DIR", REPO_ROOT / "evidence"))


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return corpus_sha256(text)


def _seed_state() -> dict[str, Any]:
    ts = "2026-12-09T01:00:00+00:00"
    corpus_sha = _sha(CORPUS_HTML)
    return {
        "meta": {
            "scenario": "S11-template-publish-per-document-exception",
            "schema_version": 1,
            "fixed_corpus_id": "fixed-corpus-s11-v1",
            "fixed_corpus_sha256": corpus_sha,
            "seeded_at": ts,
            "description": "同文双许可 + 旧审核人撤销 + 继任重发例外 + 候选切换冲突",
        },
        "corpus": {
            "id": "fixed-corpus-s11-v1",
            "text": CORPUS_HTML,
            "sha256": corpus_sha,
            "constructs": [
                {"kind": "emphasis", "tag": "em", "raw": "<em>强调文本</em>", "coverage": "base"},
                {"kind": "empty_paragraph", "tag": "p", "raw": "<p></p>", "coverage": "base"},
                {
                    "kind": "harmless_unknown_marker",
                    "tag": "x-harmless-note",
                    "raw": '<x-harmless-note data-kind="harmless" title="无害未知标记">无害未知元素</x-harmless-note>',
                    "coverage": "exception",
                    "attributes": ["data-kind", "title"],
                },
                {
                    "kind": "entity_text",
                    "tag": "#text",
                    "raw": "A&amp;B、&copy;2026、&#34;引号&#34;",
                    "coverage": "base",
                    "dom_text": 'A&B、©2026、"引号"',
                },
            ],
        },
        "reviewers": [
            {
                "id": "rev-old",
                "name": "周敬之",
                "label": "旧审核人 · 例外凭据保管人",
                "role": "exception_reviewer",
                "active": True,
                "permissions": ["template.preview", "exception.custody", "release.approve"],
                "note": "保管单份例外凭据 EXC-S11-0007；候选切换期间其权限可被撤销。",
            },
            {
                "id": "rev-new",
                "name": "林澈",
                "label": "继任审核人 · 例外重发人",
                "role": "exception_reviewer",
                "active": True,
                "permissions": ["template.preview", "exception.issue", "release.approve"],
                "note": "正在为重发 tpl-same-exc 的单份例外凭据；负责剩余未知标记记录。",
            },
            {
                "id": "admin",
                "name": "发布管理员",
                "label": "发布席值班员",
                "role": "desk_operator",
                "active": True,
                "permissions": ["desk.operate", "reviewer.revoke", "candidate.freeze"],
                "note": "执行冻结、部分批准与发布操作。",
            },
        ],
        "licenses": [
            {
                "id": "lic-base",
                "name": "标准格式许可",
                "kind": "standard",
                "description": "只允许段落、强调等基础标记及其白名单属性；未知元素一律不覆盖。",
                "allowed": {"p": [], "em": [], "strong": [], "br": []},
                "exception_scope": None,
            },
            {
                "id": "lic-exc",
                "name": "单份例外格式许可",
                "kind": "exception",
                "description": (
                    "在标准基础元素之外，凭**按模板发放、且保管人权限有效**的单份例外凭据，"
                    "额外允许无害未知标记 x-harmless-note 的 data-kind/title 属性；"
                    "规则降级（base_only）或凭据失效时附加项自动失效。"
                ),
                "base_allowed": {"p": [], "em": [], "strong": [], "br": []},
                "exception_scope": {
                    "x-harmless-note": ["data-kind", "title"],
                },
                "exception_required": True,
            },
        ],
        "templates": [
            {
                "id": "tpl-same-base",
                "name": "同文模板 A · 标准格式许可",
                "body": CORPUS_HTML,
                "body_sha256": corpus_sha,
                "license_id": "lic-base",
                "corpus_key": "fixed-corpus-s11-v1",
                "version_no": 2,
                "created_at": ts,
                "updated_at": ts,
                "saved_versions": [
                    {"version_no": 1, "sha256": corpus_sha, "saved_at": ts, "actor": "admin", "note": "初始固定语料"},
                    {"version_no": 2, "sha256": corpus_sha, "saved_at": ts, "actor": "admin", "note": "同文模板建档"},
                ],
                "last_check": None,
                "note": "与 tpl-same-exc 正文逐字相同，但只持有标准许可：未知标记必须拦截。",
            },
            {
                "id": "tpl-same-exc",
                "name": "同文模板 B · 单份例外许可",
                "body": CORPUS_HTML,
                "body_sha256": corpus_sha,
                "license_id": "lic-exc",
                "corpus_key": "fixed-corpus-s11-v1",
                "version_no": 3,
                "created_at": ts,
                "updated_at": ts,
                "saved_versions": [
                    {"version_no": 1, "sha256": corpus_sha, "saved_at": ts, "actor": "rev-old", "note": "旧审核人录入固定语料"},
                    {"version_no": 2, "sha256": corpus_sha, "saved_at": ts, "actor": "rev-old", "note": "例外凭据 EXC-S11-0007 绑定"},
                    {"version_no": 3, "sha256": corpus_sha, "saved_at": ts, "actor": "admin", "note": "候选切换前复核"},
                ],
                "last_check": None,
                "note": "与 tpl-same-base 正文逐字相同；例外覆盖未知标记，凭据由旧审核人保管。",
            },
            {
                "id": "tpl-editor",
                "name": "模板管理 · 语料编辑台",
                "body": CORPUS_HTML,
                "body_sha256": corpus_sha,
                "license_id": "lic-exc",
                "corpus_key": "fixed-corpus-s11-v1",
                "version_no": 1,
                "created_at": ts,
                "updated_at": ts,
                "saved_versions": [
                    {"version_no": 1, "sha256": corpus_sha, "saved_at": ts, "actor": "admin", "note": "模板管理保存固定语料"},
                ],
                "last_check": None,
                "note": "用于保存→重开→导出保真验证的编辑台。",
            },
        ],
        "grants": [
            {
                "id": "grp-old-0007",
                "credential": "EXC-S11-0007",
                "template_id": "tpl-same-exc",
                "license_id": "lic-exc",
                "scope": {"x-harmless-note": ["data-kind", "title"]},
                "custodian_id": "rev-old",
                "issued_by": "admin",
                "issued_at": ts,
                "status": "active",
                "reissued_from": None,
                "note": "旧审核人保管的单份例外凭据；候选 C-EXC-1 尚待切换。",
            },
            {
                "id": "grp-new-draft",
                "credential": "EXC-S11-0009-DRAFT",
                "template_id": "tpl-same-exc",
                "license_id": "lic-exc",
                "scope": {"x-harmless-note": ["data-kind", "title"]},
                "custodian_id": "rev-new",
                "issued_by": "rev-new",
                "issued_at": ts,
                "status": "pending",
                "reissued_from": "grp-old-0007",
                "note": "新审核人正在重发的例外凭据（待签发完成）。",
            },
        ],
        "candidates": [
            {
                "id": "cand-exc-1",
                "title": "候选发布 C-EXC-1（同文模板 B）",
                "template_id": "tpl-same-exc",
                "body_snapshot": CORPUS_HTML,
                "body_sha256": corpus_sha,
                "license_id": "lic-exc",
                "state": "awaiting_switch",
                "owner_id": "rev-new",
                "created_at": ts,
                "updated_at": ts,
                "frozen_snapshot": None,
                "checks": [],
                "approvals": [],
                "remaining_records": [
                    {
                        "id": "rem-exc-1",
                        "candidate_id": "cand-exc-1",
                        "template_id": "tpl-same-exc",
                        "element": "x-harmless-note",
                        "attributes": ["data-kind", "title"],
                        "reason": "exception_credential_switch_pending",
                        "detail": "未知标记依赖单份例外；旧凭据保管人权限撤销后需由继任审核人重发。",
                        "owner_id": "rev-new",
                        "owner_name": "林澈",
                        "task": "重发 EXC-S11-0009 例外凭据并按真实 DOM 回放通过",
                        "status": "open",
                        "created_at": ts,
                        "resolved_at": None,
                    }
                ],
                "note": "针对同一正文的候选发布；撤销、继任批准与候选切换在此冲突。",
            }
        ],
        "releases": [
            {
                "id": "rel-old-success",
                "version": "v1.2.0",
                "template_id": "tpl-same-exc",
                "candidate_id": None,
                "kind": "full",
                "scope": "full",
                "status": "published",
                "availability": "available",
                "is_current": False,
                "body": CORPUS_HTML,
                "body_sha256": corpus_sha,
                "published_at": "2026-11-20T09:30:00+00:00",
                "published_by": "rev-old",
                "license_snapshot": {
                    "license_id": "lic-exc",
                    "grant_id": "grp-old-0007",
                    "credential": "EXC-S11-0007",
                    "custodian_id": "rev-old",
                },
                "note": "旧审核人任内凭当时有效例外发布的旧成功版；冲突期间继续可用、可导出、可回滚，不被删除或停用。",
            }
        ],
        "samples": [
            {
                "id": "smp-em-01",
                "name": "强调元素真实 DOM 样本",
                "construct": "emphasis",
                "tag": "em",
                "stage": "initial-preview",
                "license_scope": "base",
                "reusable": True,
                "reuse_condition": "标准许可与例外许可均覆盖；撤销冲突不影响复用。",
                "basis": "固定语料 <em>强调文本</em> 经 Chromium 真实 DOM 解析/渲染捕获。",
                "artifact_bundle": "01-initial-preview.json",
                "captured": False,
                "dom_outer_html": None,
                "bundle_path": None,
                "screenshot": None,
            },
            {
                "id": "smp-empty-p-02",
                "name": "空段落真实 DOM 样本",
                "construct": "empty_paragraph",
                "tag": "p",
                "stage": "save-reopen",
                "license_scope": "base",
                "reusable": True,
                "reuse_condition": "<p></p> 空元素在保存重开后仍以原文存在，可用于空段回归。",
                "basis": "保存→重开后 textarea 原文与 source-view 文本中的空段标记。",
                "artifact_bundle": "02-save-reopen.json",
                "captured": False,
                "dom_outer_html": None,
                "bundle_path": None,
                "screenshot": None,
            },
            {
                "id": "smp-entity-04",
                "name": "实体文本真实 DOM 样本",
                "construct": "entity_text",
                "tag": "#text",
                "stage": "save-reopen",
                "license_scope": "base",
                "reusable": True,
                "reuse_condition": "源码实体写法与 DOM 解码文本双证据，任何许可档位都可复用。",
                "basis": "源码 A&amp;B/&copy;/&#34; 与浏览器 textContent A&B/©/\" 的对照样本。",
                "artifact_bundle": "02-save-reopen.json",
                "captured": False,
                "dom_outer_html": None,
                "bundle_path": None,
                "screenshot": None,
            },
            {
                "id": "smp-unknown-03",
                "name": "无害未知标记真实 DOM 样本",
                "construct": "harmless_unknown_marker",
                "tag": "x-harmless-note",
                "stage": "rule-degradation",
                "license_scope": "exception",
                "reusable": True,
                "reuse_condition": "样本本身可复用；但发布复用必须存在当前有效的单份例外凭据（新审核人重发后）。",
                "basis": "规则降级时被真实 DOM 策略拦截的 x-harmless-note 节点及其 data-kind/title 属性证据。",
                "artifact_bundle": "03-rule-degradation.json",
                "captured": False,
                "dom_outer_html": None,
                "bundle_path": None,
                "screenshot": None,
            },
        ],
        "timeline": [
            {"at": ts, "actor": "admin", "action": "seed", "target": "scenario", "detail": "载入固定语料、双许可、旧凭据与旧成功版"},
            {"at": ts, "actor": "rev-old", "action": "issue-grant", "target": "grp-old-0007", "detail": "旧审核人保管例外凭据 EXC-S11-0007"},
            {"at": ts, "actor": "rev-new", "action": "reissue-draft", "target": "grp-new-draft", "detail": "继任审核人开始重发例外（草稿 pending）"},
            {"at": ts, "actor": "admin", "action": "create-candidate", "target": "cand-exc-1", "detail": "候选发布进入 awaiting_switch，剩余记录归属林澈"},
        ],
        "seq": {"template": 3, "grant": 9, "candidate": 1, "release": 1, "remaining": 1, "timeline": 4},
    }


class PublishingStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        self.state = self._load()

    # ---- 持久化 ---------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        if STATE_PATH.exists():
            try:
                return json.loads(STATE_PATH.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass
        state = _seed_state()
        self._persist(state)
        return state

    def _persist(self, state: dict[str, Any] | None = None) -> None:
        state = state or self.state
        tmp = STATE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, STATE_PATH)

    def reset(self) -> dict[str, Any]:
        with self._lock:
            self.state = _seed_state()
            self._persist()
            self._append_timeline("system", "reset", "scenario", "场景已重置为 S11 初始冲突现场")
            return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self.state, ensure_ascii=False))

    def state_view(self) -> dict[str, Any]:
        """对外完整状态：样本附带按当前许可计算的 ``usable_under_current_license``。"""
        view = self.snapshot()
        view["samples"] = self.list_samples()
        return view

    def _append_timeline(self, actor: str, action: str, target: str, detail: str) -> None:
        self.state["timeline"].append(
            {"at": now_iso(), "actor": actor, "action": action, "target": target, "detail": detail}
        )
        del self.state["timeline"][:-200]

    # ---- 查找辅助 -------------------------------------------------------
    def _t(self, tid: str) -> dict[str, Any]:
        t = next((x for x in self.state["templates"] if x["id"] == tid), None)
        if t is None:
            raise KeyError(f"模板不存在：{tid}")
        return t

    def _license(self, lid: str) -> dict[str, Any]:
        lic = next((x for x in self.state["licenses"] if x["id"] == lid), None)
        if lic is None:
            raise KeyError(f"许可不存在：{lid}")
        return lic

    def _reviewer(self, rid: str) -> dict[str, Any]:
        r = next((x for x in self.state["reviewers"] if x["id"] == rid), None)
        if r is None:
            raise KeyError(f"审核人不存在：{rid}")
        return r

    def _grant(self, gid: str) -> dict[str, Any]:
        g = next((x for x in self.state["grants"] if x["id"] == gid), None)
        if g is None:
            raise KeyError(f"例外凭据不存在：{gid}")
        return g

    def _candidate(self, cid: str) -> dict[str, Any]:
        c = next((x for x in self.state["candidates"] if x["id"] == cid), None)
        if c is None:
            raise KeyError(f"候选发布不存在：{cid}")
        return c

    def _release(self, rid: str) -> dict[str, Any]:
        r = next((x for x in self.state["releases"] if x["id"] == rid), None)
        if r is None:
            raise KeyError(f"发布版本不存在：{rid}")
        return r

    def _enriched_grants(self, tid: str) -> list[dict[str, Any]]:
        """附带保管人当前权限状态，供策略引擎判定凭据有效性。"""
        reviewers = {r["id"]: r for r in self.state["reviewers"]}
        out: list[dict[str, Any]] = []
        for g in self.state["grants"]:
            if g["template_id"] != tid:
                continue
            g2 = dict(g)
            g2["_custodian"] = reviewers.get(g["custodian_id"], {"active": False})
            out.append(g2)
        return out

    def evaluate(self, tid: str, profile: str = PROFILE_FULL, source: str | None = None) -> dict[str, Any]:
        t = self._t(tid)
        lic = self._license(t["license_id"])
        report = evaluate_source(
            source if source is not None else t["body"],
            lic,
            self._enriched_grants(tid),
            profile if profile in (PROFILE_FULL, PROFILE_BASE_ONLY) else PROFILE_FULL,
            template_id=tid,
        )
        return report

    # ---- 模板管理 -------------------------------------------------------
    def list_templates(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.snapshot()["templates"]

    def get_template(self, tid: str) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._t(tid), ensure_ascii=False))

    def save_template(self, tid: str, body: str, actor: str = "admin", note: str | None = None) -> dict[str, Any]:
        if not isinstance(body, str):
            raise ValueError("body 必须是字符串")
        with self._lock:
            t = self._t(tid)
            t["body"] = body
            t["body_sha256"] = _sha(body)
            t["updated_at"] = now_iso()
            t["version_no"] = int(t.get("version_no", 1)) + 1
            t["saved_versions"].append(
                {
                    "version_no": t["version_no"],
                    "sha256": t["body_sha256"],
                    "saved_at": t["updated_at"],
                    "actor": actor,
                    "note": note or "模板管理保存原文（标记原样保留）",
                }
            )
            del t["saved_versions"][:-50]
            self._append_timeline(actor, "save-template", tid, f"保存原文 v{t['version_no']} sha={t['body_sha256'][:12]}")
            self._persist()
            return json.loads(json.dumps(t, ensure_ascii=False))

    def reopen_template(self, tid: str) -> dict[str, Any]:
        with self._lock:
            t = self._t(tid)
            self._append_timeline("desk", "reopen-template", tid, "重新打开模板，读取保存的原文")
            self._persist()
            return {
                "id": t["id"],
                "name": t["name"],
                "body": t["body"],
                "body_sha256": t["body_sha256"],
                "license_id": t["license_id"],
                "reopened_at": now_iso(),
                "marker_summary": [
                    {"marker": "<em>", "as_text": "<em>强调文本</em>" in t["body"]},
                    {"marker": "<p></p>", "as_text": "<p></p>" in t["body"]},
                    {"marker": "<x-harmless-note>", "as_text": "<x-harmless-note" in t["body"]},
                    {"marker": "&amp; / &copy; / &#34;", "as_text": all(x in t["body"] for x in ("&amp;", "&copy;", "&#34;"))},
                ],
            }

    def check_template(self, tid: str, profile: str = PROFILE_FULL, actor: str = "desk") -> dict[str, Any]:
        with self._lock:
            report = self.evaluate(tid, profile)
            t = self._t(tid)
            t["last_check"] = {"at": report["checked_at"], "profile": profile, "verdict": report["verdict"]}
            self._append_timeline(
                actor,
                "replay-check",
                tid,
                f"按 {t['license_id']} 回放（{profile}）：{report['verdict']}，"
                f"违规 {len(report['violations'])} 项",
            )
            self._persist()
            return report

    # ---- 审核人 / 例外凭据 ----------------------------------------------
    def list_reviewers(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.snapshot()["reviewers"]

    def revoke_reviewer(self, rid: str, actor: str = "admin", reason: str = "权限撤销") -> dict[str, Any]:
        with self._lock:
            r = self._reviewer(rid)
            if not r["active"]:
                return {"reviewer": json.loads(json.dumps(r, ensure_ascii=False)), "suspended_grants": [], "changed": False}
            r["active"] = False
            r["revoked_at"] = now_iso()
            r["revoke_reason"] = reason
            suspended: list[dict[str, Any]] = []
            for g in self.state["grants"]:
                if g["custodian_id"] == rid and g["status"] in ("active", "pending"):
                    g["status"] = "suspended"
                    g["suspended_at"] = now_iso()
                    g["suspend_reason"] = f"保管人 {r['name']} 权限已撤销：{reason}"
                    suspended.append(g["id"])
            self._append_timeline(
                actor,
                "revoke-reviewer",
                rid,
                f"撤销 {r['name']}（{r['label']}）权限；连带停用凭据 {', '.join(suspended) or '无'}",
            )
            self._persist()
            return {
                "changed": True,
                "reviewer": json.loads(json.dumps(r, ensure_ascii=False)),
                "suspended_grants": suspended,
                "message": f"已撤销 {r['name']} 的审核权限，其保管的例外凭据立即失效",
            }

    def list_grants(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.snapshot()["grants"]

    def issue_grant(
        self,
        template_id: str,
        reviewer_id: str,
        actor: str | None = None,
        scope: dict[str, list[str]] | None = None,
        note: str | None = None,
        *,
        activate: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            t = self._t(template_id)
            r = self._reviewer(reviewer_id)
            lic = self._license(t["license_id"])
            if not r["active"]:
                raise PermissionError(f"审核人 {r['name']} 权限已撤销，不能签发例外凭据")
            if "exception.issue" not in r.get("permissions", []) and r["role"] != "admin":
                raise PermissionError(f"审核人 {r['name']} 没有重发例外的权限")
            grant_scope = scope or lic.get("exception_scope") or {}
            seq = int(self.state["seq"].get("grant", 9)) + 1
            self.state["seq"]["grant"] = seq
            credential = f"EXC-S11-{seq:04d}"
            grant = {
                "id": f"grp-new-{seq:04d}",
                "credential": credential,
                "template_id": template_id,
                "license_id": t["license_id"],
                "scope": grant_scope,
                "custodian_id": reviewer_id,
                "issued_by": actor or reviewer_id,
                "issued_at": now_iso(),
                "status": "active" if activate else "pending",
                "reissued_from": "grp-old-0007" if template_id == "tpl-same-exc" else None,
                "note": note or f"继任审核人 {r['name']} 重发的单份例外凭据",
            }
            self.state["grants"].append(grant)
            # 旧草稿被正式重发取代
            for g in self.state["grants"]:
                if g["id"] == "grp-new-draft" and g["template_id"] == template_id and g["status"] == "pending":
                    g["status"] = "superseded"
                    g["superseded_by"] = grant["id"]
            self._append_timeline(
                actor or reviewer_id,
                "issue-grant",
                grant["id"],
                f"{r['name']} 为 {t['name']} 重发例外凭据 {credential}（覆盖 {sorted(grant_scope)}）",
            )
            self._persist()
            return json.loads(json.dumps(grant, ensure_ascii=False))

    def approve_grant(self, gid: str, actor: str = "admin") -> dict[str, Any]:
        with self._lock:
            g = self._grant(gid)
            r = self._reviewer(g["custodian_id"])
            if not r["active"]:
                raise PermissionError("凭据保管人权限已撤销，不能激活该凭据")
            g["status"] = "active"
            g["approved_at"] = now_iso()
            g["approved_by"] = actor
            self._append_timeline(actor, "approve-grant", gid, f"例外凭据 {g['credential']} 签发完成并生效")
            self._persist()
            return json.loads(json.dumps(g, ensure_ascii=False))

    def revoke_grant(self, gid: str, actor: str = "admin", reason: str = "凭据撤销") -> dict[str, Any]:
        with self._lock:
            g = self._grant(gid)
            g["status"] = "revoked"
            g["revoked_at"] = now_iso()
            g["revoke_reason"] = reason
            self._append_timeline(actor, "revoke-grant", gid, f"撤销例外凭据 {g['credential']}：{reason}")
            self._persist()
            return json.loads(json.dumps(g, ensure_ascii=False))

    # ---- 候选发布 -------------------------------------------------------
    def list_candidates(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.snapshot()["candidates"]

    def get_candidate(self, cid: str) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._candidate(cid), ensure_ascii=False))

    def create_candidate(self, template_id: str, title: str | None = None, actor: str = "admin") -> dict[str, Any]:
        with self._lock:
            t = self._t(template_id)
            seq = int(self.state["seq"].get("candidate", 1)) + 1
            self.state["seq"]["candidate"] = seq
            cid = f"cand-{template_id.replace('tpl-', '')}-{seq}"
            cand = {
                "id": cid,
                "title": title or f"候选发布 {cid.upper()}（{t['name']}）",
                "template_id": template_id,
                "body_snapshot": t["body"],
                "body_sha256": t["body_sha256"],
                "license_id": t["license_id"],
                "state": "draft",
                "owner_id": "rev-new" if t["license_id"] == "lic-exc" else "admin",
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "frozen_snapshot": None,
                "checks": [],
                "approvals": [],
                "remaining_records": [],
                "note": "由模板当前原文快照创建",
            }
            self.state["candidates"].append(cand)
            self._append_timeline(actor, "create-candidate", cid, f"基于 {template_id} 创建候选")
            self._persist()
            return json.loads(json.dumps(cand, ensure_ascii=False))

    def candidate_check(self, cid: str, profile: str = PROFILE_FULL, actor: str = "desk") -> dict[str, Any]:
        with self._lock:
            c = self._candidate(cid)
            # 候选使用创建时的正文快照与模板当前许可/凭据回放（许可随模板绑定解析）。
            report = self.evaluate(c["template_id"], profile, source=c["body_snapshot"])
            check = {"at": report["checked_at"], "profile": profile, "verdict": report["verdict"],
                     "violations": len(report["violations"]), "report": report}
            c["checks"].append(check)
            del c["checks"][:-20]
            c["updated_at"] = now_iso()
            if c["state"] in ("draft", "awaiting_switch", "blocked") and report["verdict"] == "pass":
                if c["state"] != "awaiting_switch":
                    c["state"] = "previewed"
            elif report["verdict"] == "blocked" and c["state"] not in ("frozen", "partial_approved", "approved", "published"):
                c["state"] = "blocked"
            self._append_timeline(
                actor, "candidate-check", cid,
                f"候选回放（{profile}）：{report['verdict']}，违规 {len(report['violations'])}",
            )
            self._persist()
            return report

    def freeze_candidate(self, cid: str, actor: str = "admin", reason: str | None = None) -> dict[str, Any]:
        with self._lock:
            c = self._candidate(cid)
            if c["state"] in ("published",):
                raise ValueError("已发布候选不能冻结")
            state_before = c["state"]
            c["state"] = "frozen"
            c["frozen_at"] = now_iso()
            c["freeze_reason"] = reason or "候选冻结，等待撤销/重发冲突确认"
            c["frozen_snapshot"] = {
                "state_before": state_before,
                "body_sha256": c["body_sha256"],
                "body_snapshot": c["body_snapshot"],
                "license_id": c["license_id"],
                "frozen_at": c["frozen_at"],
            }
            c["updated_at"] = now_iso()
            self._append_timeline(actor, "freeze-candidate", cid, c["freeze_reason"])
            self._persist()
            return json.loads(json.dumps(c, ensure_ascii=False))

    def resume_candidate(self, cid: str, actor: str = "admin") -> dict[str, Any]:
        with self._lock:
            c = self._candidate(cid)
            if c["state"] != "frozen":
                raise ValueError(f"候选当前状态 {c['state']}，无需解除冻结")
            prev = (c.get("frozen_snapshot") or {}).get("state_before", "awaiting_switch")
            allowed_prev = ("draft", "awaiting_switch", "previewed", "blocked",
                            "partial_approved", "approved")
            c["state"] = prev if prev in allowed_prev else "awaiting_switch"
            c["resumed_at"] = now_iso()
            c["frozen_snapshot"] = None
            c["updated_at"] = now_iso()
            self._append_timeline(actor, "resume-candidate", cid, f"冻结解除，回到 {c['state']}")
            self._persist()
            return json.loads(json.dumps(c, ensure_ascii=False))

    def _reusable_samples_for_base(self) -> list[dict[str, Any]]:
        return [
            json.loads(json.dumps(s, ensure_ascii=False))
            for s in self.state["samples"]
            if s.get("license_scope") == "base" and s.get("reusable")
        ]

    def approve_partial(self, cid: str, actor: str = "admin") -> dict[str, Any]:
        """先批准完全不依赖例外的部分：用 base_only 规则回放，发布基础安全片段，
        并保留/返回剩余责任记录与仍可复用的真实样本。"""
        with self._lock:
            c = self._candidate(cid)
            if c["state"] == "published":
                raise ValueError("候选已发布，无需部分批准")
            lic = self._license(c["license_id"])
            report = self.evaluate(c["template_id"], PROFILE_BASE_ONLY, source=c["body_snapshot"])
            # 部分批准只要求“基础许可子集”自身干净：base 降级下被剔除的元素
            # 必须恰好是本许可声明、且由单份例外覆盖的那些标记（即剩余记录）。
            exception_tags = set((lic.get("exception_scope") or {}).keys())
            uncovered_tags = {b["tag"] for b in report["blocked_elements"]}
            unexpected = uncovered_tags - exception_tags
            if unexpected:
                raise ValueError(
                    f"例外无关部分仍含基础许可不允许的元素：{sorted(unexpected)}，不能部分批准"
                )
            seq = int(self.state["seq"].get("release", 1)) + 1
            self.state["seq"]["release"] = seq
            rid = f"rel-partial-{seq:03d}"
            release = {
                "id": rid,
                "version": f"v0.9-partial-{seq}",
                "template_id": c["template_id"],
                "candidate_id": cid,
                "kind": "partial",
                "scope": "exception_independent",
                "status": "published",
                "availability": "available",
                "is_current": False,
                "body": report["safe_fragment"],
                "body_source": c["body_snapshot"],
                "body_sha256": _sha(report["safe_fragment"]),
                "published_at": now_iso(),
                "published_by": actor,
                "license_snapshot": {"license_id": c["license_id"], "profile": PROFILE_BASE_ONLY},
                "covers_elements": report["allowed_elements"],
                "excluded_elements": [b["tag"] for b in report["blocked_elements"]],
                "note": "仅批准完全不依赖单份例外的部分（强调/空段/实体文本）；未知标记留待继任审核人重发例外。",
            }
            self.state["releases"].append(release)
            c["approvals"].append(
                {"at": now_iso(), "actor": actor, "kind": "partial", "release_id": rid,
                 "scope": "exception_independent", "verdict": "pass"}
            )
            c["state"] = "partial_approved"
            c["updated_at"] = now_iso()
            # 确保剩余记录存在且归属明确
            if not c["remaining_records"]:
                c["remaining_records"].append(
                    {
                        "id": f"rem-exc-{int(self.state['seq'].get('remaining', 1)) + 1}",
                        "candidate_id": cid,
                        "template_id": c["template_id"],
                        "element": "x-harmless-note",
                        "attributes": ["data-kind", "title"],
                        "reason": "exception_not_covered",
                        "detail": "未知标记依赖有效单份例外；由继任审核人负责重发。",
                        "owner_id": "rev-new",
                        "owner_name": "林澈",
                        "task": "重发单份例外凭据并完成真实 DOM 回放",
                        "status": "open",
                        "created_at": now_iso(),
                        "resolved_at": None,
                    }
                )
            self._append_timeline(
                actor, "approve-partial", cid,
                f"批准例外无关部分并生成 {rid}；剩余记录归属 {c['owner_id']}；"
                f"可复用基础样本 {len(self._reusable_samples_for_base())} 个",
            )
            self._persist()
            return {
                "ok": True,
                "candidate": json.loads(json.dumps(c, ensure_ascii=False)),
                "release": json.loads(json.dumps(release, ensure_ascii=False)),
                "remaining_records": json.loads(json.dumps(c["remaining_records"], ensure_ascii=False)),
                "owner": self._reviewer(c["owner_id"]) if c["owner_id"] in [r["id"] for r in self.state["reviewers"]] else None,
                "reusable_samples": self._reusable_samples_for_base(),
                "check": report,
                "message": "已先批准不依赖例外的部分；未知标记对应的剩余记录仍由继任审核人林澈负责",
            }

    def approve_full(self, cid: str, actor: str = "admin") -> dict[str, Any]:
        """全量批准闸门：按当前有效许可（含已重发例外）回放，blocked 则拒绝。"""
        with self._lock:
            c = self._candidate(cid)
            report = self.evaluate(c["template_id"], PROFILE_FULL, source=c["body_snapshot"])
            if report["verdict"] != "pass":
                c["checks"].append({"at": report["checked_at"], "profile": PROFILE_FULL,
                                    "verdict": "blocked", "violations": len(report["violations"]), "report": report})
                c["state"] = "blocked" if c["state"] not in ("frozen",) else c["state"]
                c["updated_at"] = now_iso()
                self._append_timeline(actor, "approve-rejected", cid,
                                      f"全量批准被策略拒绝：{len(report['violations'])} 项未覆盖")
                self._persist()
                return {"ok": False, "candidate": json.loads(json.dumps(c, ensure_ascii=False)),
                        "check": report, "message": "当前许可未覆盖全部元素，不能全量批准发布"}
            c["approvals"].append({"at": now_iso(), "actor": actor, "kind": "full", "verdict": "pass"})
            c["state"] = "approved"
            c["approved_at"] = now_iso()
            c["updated_at"] = now_iso()
            self._append_timeline(actor, "approve-full", cid, "按当前许可回放通过，全量批准")
            self._persist()
            return {"ok": True, "candidate": json.loads(json.dumps(c, ensure_ascii=False)),
                    "check": report, "message": "全量批准通过，可以发布"}

    def publish_candidate(self, cid: str, actor: str = "admin") -> dict[str, Any]:
        with self._lock:
            c = self._candidate(cid)
            if c["state"] != "approved":
                raise ValueError(f"候选状态为 {c['state']}，只有已批准候选可以发布")
            report = self.evaluate(c["template_id"], PROFILE_FULL, source=c["body_snapshot"])
            if report["verdict"] != "pass":
                c["state"] = "blocked"
                self._persist()
                return {"ok": False, "check": report, "message": "发布前回放失败，已拦截"}
            seq = int(self.state["seq"].get("release", 1)) + 1
            self.state["seq"]["release"] = seq
            rid = f"rel-new-{seq:03d}"
            grants = report["effective_grants"]
            grant_snap = grants[-1] if grants else None
            release = {
                "id": rid,
                "version": f"v1.3.0-{seq}",
                "template_id": c["template_id"],
                "candidate_id": cid,
                "kind": "full",
                "scope": "full",
                "status": "published",
                "availability": "available",
                "is_current": True,
                "body": c["body_snapshot"],
                "body_source": c["body_snapshot"],
                "body_sha256": c["body_sha256"],
                "published_at": now_iso(),
                "published_by": actor,
                "license_snapshot": {
                    "license_id": c["license_id"],
                    "grant_id": grant_snap["id"] if grant_snap else None,
                    "credential": grant_snap["credential"] if grant_snap else None,
                    "custodian_id": grant_snap["custodian_id"] if grant_snap else None,
                },
                "covers_elements": report["allowed_elements"],
                "excluded_elements": [],
                "note": "冲突解决后凭继任审核人重发的有效例外全量发布；旧成功版仍保留可用。",
            }
            self.state["releases"].append(release)
            for r in self.state["releases"]:
                if r["id"] != rid and r["template_id"] == c["template_id"] and r["kind"] == "full":
                    r["is_current"] = False
            c["state"] = "published"
            c["published_release_id"] = rid
            c["updated_at"] = now_iso()
            for rec in c["remaining_records"]:
                rec["status"] = "resolved"
                rec["resolved_at"] = now_iso()
                rec["resolution"] = f"继任凭据 {release['license_snapshot']['credential']} 生效并随 {rid} 发布"
            self._append_timeline(actor, "publish", cid, f"发布生成 {rid}；剩余记录全部关闭；旧成功版继续可用")
            self._persist()
            return {"ok": True, "candidate": json.loads(json.dumps(c, ensure_ascii=False)),
                    "release": json.loads(json.dumps(release, ensure_ascii=False)),
                    "check": report,
                    "old_releases_available": [
                        json.loads(json.dumps(r, ensure_ascii=False))
                        for r in self.state["releases"]
                        if r["template_id"] == c["template_id"] and r["id"] != rid and r.get("availability") == "available"
                    ],
                    "message": f"已发布 {rid}；未被当前许可覆盖的元素均未发布"}

    def rollback_release(self, rid: str, actor: str = "admin") -> dict[str, Any]:
        with self._lock:
            r = self._release(rid)
            t = self._t(r["template_id"])
            seq = int(self.state["seq"].get("candidate", 1)) + 1
            self.state["seq"]["candidate"] = seq
            cid = f"cand-rollback-{seq}"
            cand = {
                "id": cid,
                "title": f"回滚候选（来自 {r['id']} / {r['version']}）",
                "template_id": r["template_id"],
                "body_snapshot": r["body"],
                "body_sha256": _sha(r["body"]),
                "license_id": t["license_id"],
                "state": "draft",
                "owner_id": "rev-new",
                "created_at": now_iso(),
                "updated_at": now_iso(),
                "frozen_snapshot": None,
                "checks": [],
                "approvals": [],
                "remaining_records": [],
                "rolled_back_from": rid,
                "note": f"旧成功版 {r['version']} 继续可用，回滚生成新候选；发布仍须通过当前许可回放。",
            }
            self.state["candidates"].append(cand)
            self._append_timeline(actor, "rollback", rid, f"旧版本继续可用，基于它创建回滚候选 {cid}")
            self._persist()
            return {"ok": True, "candidate": json.loads(json.dumps(cand, ensure_ascii=False)),
                    "release": json.loads(json.dumps(r, ensure_ascii=False)),
                    "message": f"旧成功版 {r['version']} 仍可导出/查看；已据此创建回滚候选 {cid}"}

    # ---- 样本 / 证据 ----------------------------------------------------
    def list_samples(self, *, only_reusable: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for s in self.state["samples"]:
                item = json.loads(json.dumps(s, ensure_ascii=False))
                item["usable_under_current_license"] = self._sample_currently_usable(s)
                if only_reusable and not item["reusable"]:
                    continue
                out.append(item)
            return out

    def _sample_currently_usable(self, s: dict[str, Any]) -> bool:
        if s["license_scope"] == "base":
            return True
        # 例外样本：仅当 tpl-same-exc 当前 full 回放通过（存在有效新/旧凭据）
        try:
            return self.evaluate("tpl-same-exc", PROFILE_FULL)["verdict"] == "pass"
        except KeyError:
            return False

    def register_samples(self, samples: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with self._lock:
            by_id = {s["id"]: s for s in self.state["samples"]}
            saved = []
            for incoming in samples:
                sid = incoming.get("id")
                if not sid or sid not in by_id:
                    continue
                target = by_id[sid]
                for key in ("captured", "dom_outer_html", "dom_text", "bundle_path", "screenshot",
                            "observed_tag", "observed_attrs", "captured_at", "stage"):
                    if key in incoming:
                        target[key] = incoming[key]
                target["captured"] = bool(incoming.get("captured", True))
                saved.append(json.loads(json.dumps(target, ensure_ascii=False)))
            self._append_timeline("regression", "register-samples", "samples", f"登记 {len(saved)} 个真实浏览器 DOM 样本证据")
            self._persist()
            return saved

    def evidence_index(self) -> list[dict[str, Any]]:
        known = [
            ("01-initial-preview.json", "initial-preview", "初次预览：允许元素/文字/属性/请求"),
            ("02-save-reopen.json", "save-reopen", "保存重开：原文标记保真与导出"),
            ("03-rule-degradation.json", "rule-degradation", "规则降级：未知标记拦截证据"),
            ("conflict-flow.json", "conflict-flow", "撤销/重发/冻结/部分批准冲突流程"),
            ("samples-reusable.json", "samples", "仍可复用的真实样本清单"),
            ("index.json", "index", "回归证据索引"),
        ]
        items = []
        for filename, key, title in known:
            p = EVIDENCE_DIR / filename
            items.append({
                "key": key, "file": filename, "title": title,
                "exists": p.exists(),
                "size": p.stat().st_size if p.exists() else 0,
                "path": str(p),
            })
        if EVIDENCE_DIR.exists():
            for p in sorted(EVIDENCE_DIR.glob("*.json")):
                if p.name not in {i["file"] for i in items}:
                    items.append({"key": p.stem, "file": p.name, "title": p.stem,
                                  "exists": True, "size": p.stat().st_size, "path": str(p)})
        return items

    def read_evidence(self, name: str) -> dict[str, Any]:
        safe = Path(name).name  # 防路径穿越
        p = EVIDENCE_DIR / safe
        if not p.exists() or p.suffix != ".json":
            raise FileNotFoundError(name)
        return json.loads(p.read_text(encoding="utf-8"))

    def evidence_file_path(self, name: str) -> Path:
        safe = Path(name).name
        p = EVIDENCE_DIR / safe
        if not p.exists():
            raise FileNotFoundError(name)
        return p

    # ---- 请求日志 -------------------------------------------------------
    def append_request_log(self, entry: dict[str, Any]) -> None:
        try:
            REQUEST_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with REQUEST_LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def read_request_log(self, limit: int = 200) -> list[dict[str, Any]]:
        if not REQUEST_LOG_PATH.exists():
            return []
        lines = REQUEST_LOG_PATH.read_text(encoding="utf-8").splitlines()[-limit:]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    # ---- 一键冲突演示（供编排/验收） ------------------------------------
    def conflict_demo(self) -> dict[str, Any]:
        self.reset()
        trace: list[dict[str, Any]] = []

        def step(name: str, fn) -> None:
            try:
                result = fn()
                trace.append({"step": name, "ok": True, "result": result if isinstance(result, (str, int, float, bool)) else _brief(result)})
            except Exception as exc:  # noqa: BLE001
                trace.append({"step": name, "ok": False, "error": str(exc)})

        step("initial-exc-pass", lambda: self.check_template("tpl-same-exc", PROFILE_FULL, actor="demo")["verdict"])
        step("base-template-blocked", lambda: self.check_template("tpl-same-base", PROFILE_FULL, actor="demo")["verdict"])
        step("degradation-blocked", lambda: self.check_template("tpl-same-exc", PROFILE_BASE_ONLY, actor="demo")["verdict"])
        step("revoke-old", lambda: self.revoke_reviewer("rev-old", actor="admin", reason="候选切换期间权限撤销"))
        step("after-revoke-blocked", lambda: self.candidate_check("cand-exc-1", PROFILE_FULL, actor="demo")["verdict"])
        step("partial-approve", lambda: self.approve_partial("cand-exc-1", actor="admin")["release"]["id"])
        step("freeze--remaining-candidate", lambda: self.freeze_candidate("cand-exc-1", actor="admin", reason="例外剩余记录等待新审核人重发确认"))
        step("reissue-new", lambda: self.issue_grant("tpl-same-exc", "rev-new", actor="rev-new")["credential"])
        step("resume", lambda: self.resume_candidate("cand-exc-1", actor="admin")["state"])
        step("full-approve", lambda: self.approve_full("cand-exc-1", actor="rev-new")["ok"])
        step("publish", lambda: self.publish_candidate("cand-exc-1", actor="admin")["release"]["id"])
        step("old-release-still-available", lambda: self._release("rel-old-success")["availability"])
        step("rollback-old", lambda: self.rollback_release("rel-old-success", actor="admin")["candidate"]["id"])
        return {"trace": trace, "state": self.state_view()}


def _brief(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _brief(v) for k, v in list(obj.items())[:12] if k not in ("body_snapshot", "body", "check")}
    if isinstance(obj, list):
        return [_brief(v) for v in obj[:6]]
    return obj


publish_store = PublishingStore()
