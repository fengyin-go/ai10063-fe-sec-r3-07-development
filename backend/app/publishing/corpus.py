"""S11 固定语料：全流程唯一权威正文。

语料只包含四类构造，刻意覆盖任务要求的全部证据维度：

1. 强调：``<em>强调文本</em>``（基础许可允许）；
2. 空段：``<p></p>``（允许空元素）；
3. 无害未知标记：``<x-harmless-note data-kind="harmless" title="...">``
   （HTML 真实 DOM 中是自定义未知元素，仅被单份例外许可覆盖）；
4. 实体文本：``A&amp;B``、``&copy;2026``、``&#34;引号&#34;``
   （源码保持实体写法，浏览器 DOM 的 textContent 会解码为真实字符）。

模板保存 / 重开 / 导出全程保留这里的原始字符串，不做转义改写或标签剥离；
策略判定只在“预览回放 / 发布闸门”时对 DOM 树进行。
"""
from __future__ import annotations

import hashlib

CORPUS_ID = "fixed-corpus-s11-v1"

CORPUS_HTML = (
    '<p>发布固定语料：这里有<em>强调文本</em>。</p>\n'
    '<p></p>\n'
    '<x-harmless-note data-kind="harmless" title="无害未知标记">'
    "无害未知元素</x-harmless-note>\n"
    '<p>实体文本：A&amp;B、&copy;2026、&#34;引号&#34;。</p>'
)

# 语料中允许出现的构造清单（用于自检与证据说明），不引入其他标签。
CORPUS_CONSTRUCTS = [
    {
        "kind": "emphasis",
        "tag": "em",
        "raw": "<em>强调文本</em>",
        "license_coverage": "base",
        "description": "强调标记，标准格式许可允许",
    },
    {
        "kind": "empty_paragraph",
        "tag": "p",
        "raw": "<p></p>",
        "license_coverage": "base",
        "description": "空段落，允许的空元素",
    },
    {
        "kind": "harmless_unknown_marker",
        "tag": "x-harmless-note",
        "raw": '<x-harmless-note data-kind="harmless" title="无害未知标记">无害未知元素</x-harmless-note>',
        "license_coverage": "exception",
        "description": "无害未知自定义标记，仅单份例外凭据覆盖",
        "attributes": ["data-kind", "title"],
    },
    {
        "kind": "entity_text",
        "tag": "#text",
        "raw": "A&amp;B、&copy;2026、&#34;引号&#34;",
        "license_coverage": "base",
        "description": "实体文本；源码保留实体，DOM 文本为 A&B、©2026、\"引号\"",
        "dom_text": 'A&B、©2026、"引号"',
    },
]


def corpus_sha256(text: str | None = None) -> str:
    return hashlib.sha256((CORPUS_HTML if text is None else text).encode("utf-8")).hexdigest()


def corpus_bytes() -> bytes:
    return CORPUS_HTML.encode("utf-8")
