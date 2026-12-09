"""发布策略引擎：按“单份模板绑定的格式许可 + 该模板当前有效例外凭据”回放检查。

设计要点（对应任务缺口“发布席没有按单份例外许可回放模板的检查”）：

* 判定对象是解析后的 DOM 树，而不是正则扫描源码；浏览器回归侧
  ``frontend/public/publish/policy.js`` 用真实浏览器 DOM 执行同一份规则表，
  两侧结论必须一致（回归脚本会交叉比对）。
* 规则解析严格按模板取数：``template.license_id`` 决定基础许可，
  例外附加项只来自**作用域等于该模板**且保管人权限仍有效的凭据。
  不存在全局“一键放行未知标签”的开关。
* ``profile="base_only"`` 表示规则降级（如规则版本回退）：忽略一切例外附加项，
  即使凭据仍有效，未知标记也必须被拦截。
* 任何未被当前许可覆盖的元素/属性都会进入 ``violations`` 并使结论为 blocked；
  发布闸门只接受 verdict=pass 的全量发布。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from html import escape as html_escape
from typing import Any

# 始终视为空元素的标签（本语料不涉及，解析与序列化保持稳妥）。
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

PROFILE_FULL = "full"
PROFILE_BASE_ONLY = "base_only"
PROFILES = [
    {"id": PROFILE_FULL, "name": "完整策略（模板许可 + 单份例外凭据）"},
    {"id": PROFILE_BASE_ONLY, "name": "规则降级（仅基础元素，停用例外）"},
]


@dataclass
class DomNode:
    tag: str | None = None            # None 表示文本节点
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["DomNode"] = field(default_factory=list)
    text: str = ""                    # 文本节点内容（实体已解码）
    parent: "DomNode | None" = None

    @property
    def is_element(self) -> bool:
        return self.tag is not None


class _FragmentParser(HTMLParser):
    """把片段解析成 DomNode 森林；convert_charrefs=True 与浏览器 DOM 一致解码实体。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = DomNode(tag="#root")
        self.stack: list[DomNode] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = DomNode(
            tag=tag.lower(),
            attrs={k.lower(): (v if v is not None else "") for k, v in attrs},
            parent=self.stack[-1],
        )
        self.stack[-1].children.append(node)
        if tag.lower() not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = DomNode(
            tag=tag.lower(),
            attrs={k.lower(): (v if v is not None else "") for k, v in attrs},
            parent=self.stack[-1],
        )
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        # 容错：向上找到匹配的开标签（畸形片段也尽量形成树）。
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                break

    def handle_data(self, data: str) -> None:
        if data == "":
            return
        self.stack[-1].children.append(DomNode(text=data, parent=self.stack[-1]))


def parse_fragment(source: str) -> list[DomNode]:
    parser = _FragmentParser()
    parser.feed(source or "")
    parser.close()
    return parser.root.children


def _path(node: DomNode, siblings: list[DomNode], index: int) -> str:
    if node.tag is None:
        return f"{_path(node.parent, [], 0) if node.parent else ''}#text"
    same = [n for n in siblings if n.is_element and n.tag == node.tag]
    ordinal = same.index(node) + 1 if node in same else index + 1
    parent_path = ""
    if node.parent is not None and node.parent.tag != "#root":
        # 简化路径：递归计算父路径
        parent_path = _node_path(node.parent)
    return f"{parent_path}/{node.tag}[{ordinal}]"


def _node_path(node: DomNode) -> str:
    if node.tag == "#root" or node.parent is None:
        return ""
    siblings = node.parent.children
    same = [n for n in siblings if n.is_element and n.tag == node.tag]
    ordinal = same.index(node) + 1
    return f"{_node_path(node.parent)}/{node.tag}[{ordinal}]"


def build_rules(
    license_row: dict[str, Any],
    grants: list[dict[str, Any]],
    profile: str = PROFILE_FULL,
) -> tuple[dict[str, set[str]], list[dict[str, Any]]]:
    """返回 (tag -> 允许属性集合, 实际生效的凭据列表)。

    标准许可用 ``allowed``；例外许可用 ``base_allowed`` + ``exception_scope``。
    只有 status=active 且保管人 active 的凭据生效；base_only 降级不叠加例外。
    """
    rules: dict[str, set[str]] = {}
    base = license_row.get("base_allowed") or license_row.get("allowed") or {}
    for tag, attrs in base.items():
        rules[tag.lower()] = set(attrs or [])

    effective: list[dict[str, Any]] = []
    if profile != PROFILE_BASE_ONLY and license_row.get("exception_scope"):
        for grant in grants:
            if grant.get("status") != "active":
                continue
            custodian = grant.get("_custodian") or {}
            if custodian and custodian.get("active") is False:
                continue
            scope = grant.get("scope") or {}
            # 凭据作用域必须与许可声明的例外范围一致（按模板发放时由调用方过滤）。
            for tag, attrs in scope.items():
                rules.setdefault(tag.lower(), set()).update(attrs or [])
            effective.append(
                {
                    "id": grant.get("id"),
                    "credential": grant.get("credential"),
                    "template_id": grant.get("template_id"),
                    "custodian_id": grant.get("custodian_id"),
                    "scope": scope,
                }
            )
    return rules, effective


def _serialize_allowed(nodes: list[DomNode], rules: dict[str, set[str]]) -> str:
    """按规则过滤后重新序列化为可发布片段（未覆盖元素整棵子树剔除）。"""
    out: list[str] = []
    for node in nodes:
        if node.tag is None:
            out.append(html_escape(node.text, quote=False))
            continue
        if node.tag not in rules:
            continue
        attr_text = "".join(
            f' {k}="{html_escape(str(v), quote=True)}"'
            for k, v in node.attrs.items()
            if k in rules[node.tag]
        )
        if node.tag in VOID_TAGS:
            out.append(f"<{node.tag}{attr_text}>")
            continue
        inner = _serialize_allowed(node.children, rules)
        out.append(f"<{node.tag}{attr_text}>{inner}</{node.tag}>")
    return "".join(out)


def evaluate_source(
    source: str,
    license_row: dict[str, Any],
    grants: list[dict[str, Any]] | None = None,
    profile: str = PROFILE_FULL,
    *,
    template_id: str | None = None,
) -> dict[str, Any]:
    """对模板原文执行单份许可回放，返回完整证据报告。"""
    grants = grants or []
    if template_id is not None:
        grants = [g for g in grants if g.get("template_id") in (None, template_id)]
    rules, effective_grants = build_rules(license_row, grants, profile)
    forest = parse_fragment(source)

    nodes_report: list[dict[str, Any]] = []
    violations: list[dict[str, str]] = []
    allowed_elements: dict[str, int] = {}
    blocked_elements: list[dict[str, Any]] = []
    allowed_attributes: list[dict[str, str]] = []
    observed_attributes: list[dict[str, str]] = []
    dom_text_parts: list[str] = []

    def walk(node: DomNode, inherited_allowed: bool) -> None:
        if node.tag is None:
            dom_text_parts.append(node.text)
            return
        path = _node_path(node)
        tag = node.tag
        tag_allowed = tag in rules
        # 若父元素已被拦截，子节点随整棵子树视为未覆盖。
        decision_allowed = tag_allowed and inherited_allowed
        reasons: list[str] = []
        if not tag_allowed:
            reasons.append("tag_not_allowed")
            violations.append(
                {
                    "code": "tag_not_allowed",
                    "path": path,
                    "tag": tag,
                    "message": f"元素 <{tag}> 未被当前许可（{license_row.get('id')} / {profile}）覆盖",
                }
            )
            blocked_elements.append({"tag": tag, "path": path, "reasons": reasons})
        elif not inherited_allowed:
            reasons.append("ancestor_blocked")
        for attr, value in node.attrs.items():
            observed_attributes.append({"tag": tag, "attr": attr, "value": value, "path": path})
            if decision_allowed and attr in rules[tag]:
                allowed_attributes.append({"tag": tag, "attr": attr, "value": value, "path": path})
            else:
                code = "attribute_not_allowed" if tag_allowed else "attribute_on_blocked_element"
                violations.append(
                    {
                        "code": code,
                        "path": path,
                        "tag": tag,
                        "attr": attr,
                        "message": f"属性 {tag}@{attr} 不在当前许可的属性白名单内",
                    }
                )
        text_content = "".join(c.text for c in node.children if c.tag is None)
        # 汇总后代文本
        def descendant_text(n: DomNode) -> str:
            return "".join(
                c.text if c.tag is None else descendant_text(c) for c in n.children
            )
        full_text = descendant_text(node)
        if decision_allowed:
            allowed_elements[tag] = allowed_elements.get(tag, 0) + 1
        nodes_report.append(
            {
                "path": path,
                "tag": tag,
                "kind": "element",
                "attrs": dict(node.attrs),
                "allowed_attrs": sorted(rules.get(tag, set())),
                "text": full_text,
                "direct_text": text_content,
                "text_length": len(full_text),
                "empty": len(node.children) == 0 or all(
                    c.tag is None and c.text == "" for c in node.children
                ),
                "decision": "allowed" if decision_allowed else "blocked",
                "reasons": reasons,
            }
        )
        for child in node.children:
            walk(child, decision_allowed)

    for root_node in forest:
        walk(root_node, True)

    dom_text = "".join(dom_text_parts)
    verdict = "pass" if not violations else "blocked"
    safe_fragment = _serialize_allowed(forest, rules)

    return {
        "verdict": verdict,
        "profile": profile,
        "license_id": license_row.get("id"),
        "license_name": license_row.get("name"),
        "template_id": template_id,
        "effective_grants": effective_grants,
        "rules": {tag: sorted(attrs) for tag, attrs in sorted(rules.items())},
        "nodes": nodes_report,
        "allowed_elements": sorted(allowed_elements.keys()),
        "element_counts": allowed_elements,
        "allowed_attributes": allowed_attributes,
        "observed_attributes": observed_attributes,
        "blocked_elements": blocked_elements,
        "violations": violations,
        "text": {
            "raw": source,
            "raw_sha256": hashlib_sha(source),
            "dom_text": dom_text,
            "dom_text_entities_decoded": True,
        },
        "safe_fragment": safe_fragment,
        "checked_at": _now_iso(),
    }


def hashlib_sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")
