"""监管主体业务幂等键：inner_code 优先，无内码回退规范化主体名。"""

from __future__ import annotations

import re

_WS_RE = re.compile(r"[\s\u3000]+")


def normalize_subject_name(name: str) -> str:
    """去除所有空白字符（含全角空格）的主体名。"""
    return _WS_RE.sub("", str(name or "")).strip()


def build_identity_key(subject_name: str, inner_code: str | None = None) -> str:
    """生成统一业务身份键：

    - 有企业内码 → inner_code（与白名单/图谱内码对齐）；
    - 无内码   → "NAME:" + 规范化主体名（去空白）。

    用于 blacklist.identity_key 唯一索引，保证数据库级幂等。
    """
    code = str(inner_code or "").strip()
    if code:
        return code
    normalized = normalize_subject_name(subject_name)
    return f"NAME:{normalized}" if normalized else ""
