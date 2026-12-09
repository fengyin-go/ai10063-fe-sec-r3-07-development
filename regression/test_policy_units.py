#!/usr/bin/env python3
"""S11 发布策略与状态机的进程内单元测试（标准库 unittest，无需起服务）。

运行：python3 test_policy_units.py
它会把发布域状态重定向到临时目录，避免污染 runtime/state.json。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

_TMP = tempfile.mkdtemp(prefix="s11-unit-")
os.environ["PUBLISH_STATE"] = str(Path(_TMP) / "state.json")
os.environ["PUBLISH_RUNTIME_DIR"] = _TMP
os.environ["PUBLISH_EVIDENCE_DIR"] = str(Path(_TMP) / "evidence")

from app.publishing.corpus import CORPUS_HTML, CORPUS_CONSTRUCTS  # noqa: E402
from app.publishing.policy import (  # noqa: E402
    PROFILE_BASE_ONLY,
    evaluate_source,
)
from app.publishing.store import publish_store  # noqa: E402


def lic_base():
    return {"id": "lic-base", "name": "标准", "allowed": {"p": [], "em": [], "strong": [], "br": []}}


def lic_exc():
    return {"id": "lic-exc", "name": "例外", "base_allowed": {"p": [], "em": []},
            "exception_scope": {"x-harmless-note": ["data-kind", "title"]}}


def grant_active():
    return {"id": "g1", "credential": "EXC-1", "template_id": "t", "status": "active",
            "custodian_id": "u1", "scope": {"x-harmless-note": ["data-kind", "title"]},
            "_custodian": {"active": True}}


class CorpusTests(unittest.TestCase):
    def test_corpus_contains_exactly_required_constructs(self):
        for marker in ("<em>强调文本</em>", "<p></p>", "<x-harmless-note",
                       "data-kind=\"harmless\"", "A&amp;B", "&copy;", "&#34;"):
            self.assertIn(marker, CORPUS_HTML)
        kinds = {c["kind"] for c in CORPUS_CONSTRUCTS}
        self.assertEqual(kinds, {"emphasis", "empty_paragraph",
                                 "harmless_unknown_marker", "entity_text"})


class PolicyTests(unittest.TestCase):
    def test_base_license_blocks_unknown(self):
        r = evaluate_source(CORPUS_HTML, lic_base(), [], "full", template_id="t")
        self.assertEqual(r["verdict"], "blocked")
        self.assertIn("x-harmless-note", [b["tag"] for b in r["blocked_elements"]])
        self.assertNotIn("x-harmless-note", r["allowed_elements"])
        self.assertTrue(any(v["code"] == "tag_not_allowed" for v in r["violations"]))

    def test_exception_grant_allows_unknown_and_attrs(self):
        r = evaluate_source(CORPUS_HTML, lic_exc(), [grant_active()], "full", template_id="t")
        self.assertEqual(r["verdict"], "pass", msg=r["violations"])
        self.assertIn("x-harmless-note", r["allowed_elements"])
        attrs = {(a["tag"], a["attr"]) for a in r["allowed_attributes"]}
        self.assertIn(("x-harmless-note", "data-kind"), attrs)
        self.assertIn(("x-harmless-note", "title"), attrs)
        # 实体被 HTML 解析器解码为 DOM 文本
        self.assertIn('A&B、©2026、"引号"', r["text"]["dom_text"])
        # 原文保持实体写法
        self.assertIn("&amp;", r["text"]["raw"])

    def test_revoked_custodian_grant_not_effective(self):
        g = grant_active()
        g["_custodian"] = {"active": False}
        r = evaluate_source(CORPUS_HTML, lic_exc(), [g], "full", template_id="t")
        self.assertEqual(r["verdict"], "blocked")
        self.assertEqual(r["effective_grants"], [])

    def test_base_only_degradation_ignores_exception(self):
        r = evaluate_source(CORPUS_HTML, lic_exc(), [grant_active()],
                            PROFILE_BASE_ONLY, template_id="t")
        self.assertEqual(r["verdict"], "blocked")
        self.assertEqual(r["effective_grants"], [])
        self.assertNotIn("x-harmless-note", r["safe_fragment"])
        self.assertIn("<em>强调文本</em>", r["safe_fragment"])

    def test_attribute_not_whitelisted_is_violation(self):
        src = '<p><x-harmless-note data-kind="x" onload="bad">n</x-harmless-note></p>'
        r = evaluate_source(src, lic_exc(), [grant_active()], "full", template_id="t")
        codes = {(v["code"], v.get("attr")) for v in r["violations"]}
        self.assertIn(("attribute_not_allowed", "onload"), codes)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        publish_store.reset()

    def test_seed_has_two_same_body_templates_different_licenses(self):
        st = publish_store.snapshot()
        a = next(t for t in st["templates"] if t["id"] == "tpl-same-base")
        b = next(t for t in st["templates"] if t["id"] == "tpl-same-exc")
        self.assertEqual(a["body"], b["body"])
        self.assertNotEqual(a["license_id"], b["license_id"])

    def test_full_conflict_sequence(self):
        self.assertEqual(publish_store.check_template("tpl-same-exc", "full")["verdict"], "pass")
        self.assertEqual(publish_store.check_template("tpl-same-base", "full")["verdict"], "blocked")
        self.assertEqual(publish_store.revoke_reviewer("rev-old")["suspended_grants"],
                         ["grp-old-0007"])
        self.assertEqual(publish_store.candidate_check("cand-exc-1", "full")["verdict"], "blocked")
        partial = publish_store.approve_partial("cand-exc-1")
        self.assertEqual(partial["release"]["scope"], "exception_independent")
        self.assertEqual(partial["remaining_records"][0]["owner_id"], "rev-new")
        self.assertTrue(all(s["license_scope"] == "base" for s in partial["reusable_samples"]))
        publish_store.freeze_candidate("cand-exc-1")
        g = publish_store.issue_grant("tpl-same-exc", "rev-new", actor="rev-new")
        self.assertEqual(g["status"], "active")
        publish_store.resume_candidate("cand-exc-1")
        self.assertTrue(publish_store.approve_full("cand-exc-1")["ok"])
        pub = publish_store.publish_candidate("cand-exc-1")
        self.assertTrue(pub["ok"])
        old = publish_store._release("rel-old-success")  # noqa: SLF001
        self.assertEqual(old["availability"], "available")
        rb = publish_store.rollback_release("rel-old-success")
        self.assertTrue(rb["candidate"]["id"].startswith("cand-rollback-"))

    def test_revoked_reviewer_cannot_issue(self):
        publish_store.revoke_reviewer("rev-old")
        with self.assertRaises(PermissionError):
            publish_store.issue_grant("tpl-same-exc", "rev-old")

    def test_policy_blocked_publish_gate(self):
        publish_store.revoke_reviewer("rev-old")
        publish_store.candidate_check("cand-exc-1")
        # 未重发例外时全量批准被拒
        res = publish_store.approve_full("cand-exc-1")
        self.assertFalse(res["ok"])
        with self.assertRaises(ValueError):
            publish_store.publish_candidate("cand-exc-1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
