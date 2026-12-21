"""搜索关键词转义与高亮：把用户输入里的 % _ \\ 当普通字符匹配。"""
import re

from markupsafe import Markup, escape


def like_contains(kw):
    """包含匹配：'%' + 转义后的关键词 + '%'。配合 .like(pattern, escape='\\\\') 使用。"""
    escaped = (kw or '').replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return '%' + escaped + '%'


def like_prefix(prefix):
    """前缀匹配：转义后的前缀 + '%'。配合 .like(pattern, escape='\\\\') 使用。"""
    escaped = (prefix or '').replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return escaped + '%'


def highlight(text, kw, limit=None):
    """把文本里的关键词包上 <mark> 并返回安全的 Markup。

    安全做法：先按关键词切分原文，每一段原文都经过 MarkupSafe.escape 转义，
    只有我们自己拼的 <mark> 标签是「原样 HTML」，因此用户输入里的 <script> 等
    不会被当成标签执行（不存在先拼 HTML 再替换被绕过的问题）。
    """
    text = '' if text is None else str(text)
    kw = (kw or '').strip()
    if limit and len(text) > limit:
        text = text[:limit] + '…'
    if not kw:
        return Markup(escape(text))

    pattern = re.compile(re.escape(kw), re.IGNORECASE)
    parts = []
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            parts.append(escape(text[pos:m.start()]))
        parts.append(Markup('<mark>'))
        parts.append(escape(m.group(0)))
        parts.append(Markup('</mark>'))
        pos = m.end()
    if pos < len(text):
        parts.append(escape(text[pos:]))
    return Markup('').join(parts)
