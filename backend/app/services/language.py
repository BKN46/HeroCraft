from __future__ import annotations

import re
import unicodedata
from typing import Any

from opencc import OpenCC


_OPENCC = OpenCC("t2s")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#-]*")
_ACRONYM_RE = re.compile(r"[A-Z0-9.+#-]+")
_SOURCE_TITLE_RE = re.compile(r"《[^《》]{1,80}》")
_SOURCE_PREFIX_TITLE_RE = re.compile(r"(?:出处|来源|作品|出自)[:：]\s*[A-Za-z0-9][A-Za-z0-9 .:+#&'’!?,/-]{0,80}")
TEXT_FIELDS = ("name", "description", "character_summary", "specialty", "weakness", "basis_note", "failure_reason")
OBJECT_TEXT_FIELDS = ("name", "description", "character_summary", "specialty", "weakness")
GENERIC_FAILURE_REASON = "该组合没有形成有依据的新对象。"


def to_simplified_text(value: str | None) -> str | None:
    if value is None:
        return None
    converted = _OPENCC.convert(value).strip()
    return converted


def _is_allowed_acronym(token: str) -> bool:
    compact = token.replace(" ", "")
    if not 2 <= len(compact) <= 12:
        return False
    if not _ACRONYM_RE.fullmatch(compact):
        return False
    return any("A" <= char <= "Z" for char in compact)


def contains_chinese(value: str) -> bool:
    return bool(_CJK_RE.search(value))


def contains_invalid_text_controls(value: str) -> bool:
    return any((ord(char) < 32 and char not in "\t\n\r") or char == "\ufffd" for char in value)


def _strip_allowed_source_titles(value: str) -> str:
    stripped = _SOURCE_TITLE_RE.sub("《作品》", value)
    return _SOURCE_PREFIX_TITLE_RE.sub("出处：作品", stripped)


def contains_disallowed_latin(value: str, *, allow_source_titles: bool = False) -> bool:
    checked = _strip_allowed_source_titles(value) if allow_source_titles else value
    for match in _LATIN_TOKEN_RE.finditer(checked):
        token = match.group(0)
        if any(("A" <= char <= "Z") or ("a" <= char <= "z") for char in token) and not _is_allowed_acronym(token):
            return True
    return False


def is_simplified_chinese_text(
    value: str | None,
    *,
    allow_acronym_only: bool = False,
    allow_source_titles: bool = False,
) -> bool:
    if value is None:
        return True
    text = value.strip()
    if not text:
        return False
    if to_simplified_text(text) != text:
        return False
    if contains_invalid_text_controls(text):
        return False
    if contains_disallowed_latin(text, allow_source_titles=allow_source_titles):
        return False
    if contains_chinese(text):
        return True
    return allow_acronym_only and _is_allowed_acronym(text)


def validate_simplified_chinese_text(
    value: str | None,
    field_name: str,
    *,
    required: bool = False,
    allow_acronym_only: bool = False,
    allow_source_titles: bool = False,
) -> str | None:
    text = to_simplified_text(value)
    if text in (None, ""):
        if required:
            raise ValueError(f"{field_name} must use Simplified Chinese")
        return text
    if not is_simplified_chinese_text(
        text,
        allow_acronym_only=allow_acronym_only,
        allow_source_titles=allow_source_titles,
    ):
        raise ValueError(f"{field_name} must use Simplified Chinese")
    return text


def validate_failure_reason_language(value: str | None) -> str:
    text = validate_simplified_chinese_text(value, "failure_reason", required=True)
    assert text is not None
    return text


def normalize_llm_object_result(result: Any) -> Any:
    for field in TEXT_FIELDS:
        current = getattr(result, field, None)
        if isinstance(current, str):
            setattr(result, field, to_simplified_text(current))
    emoji = getattr(result, "emoji", None)
    if isinstance(emoji, str):
        setattr(result, "emoji", normalize_emoji_text(emoji))
    return result


def _emoji_clusters(value: str) -> list[str]:
    clusters: list[str] = []
    cluster = ""
    join_next = False
    for char in value.strip():
        codepoint = ord(char)
        attaches_to_previous = (
            char in {"\ufe0e", "\ufe0f", "\u20e3"}
            or char == "\u200d"
            or 0x1F3FB <= codepoint <= 0x1F3FF
            or unicodedata.combining(char) != 0
            or join_next
        )
        if not cluster:
            cluster = char
        elif attaches_to_previous:
            cluster += char
        else:
            clusters.append(cluster)
            cluster = char
        join_next = char == "\u200d"
    if cluster:
        clusters.append(cluster)
    return clusters


def normalize_emoji_text(value: str | None, *, max_clusters: int = 4) -> str:
    clusters = _emoji_clusters(value or "")
    if not clusters:
        return "✨"
    return "".join(clusters[:max_clusters])


def normalize_object_attrs(attrs: dict[str, Any], *, strict: bool = True) -> dict[str, Any]:
    normalized = dict(attrs)
    for field in OBJECT_TEXT_FIELDS:
        value = normalized.get(field)
        if isinstance(value, str):
            normalized[field] = to_simplified_text(value)
    if isinstance(normalized.get("emoji"), str):
        normalized["emoji"] = normalize_emoji_text(normalized["emoji"])
    if strict:
        if "name" in normalized:
            validate_simplified_chinese_text(normalized.get("name"), "name", required=True, allow_acronym_only=True)
        for field in ("description", "character_summary", "specialty", "weakness"):
            if normalized.get(field) not in (None, ""):
                validate_simplified_chinese_text(
                    normalized.get(field),
                    field,
                    allow_source_titles=field == "description",
                )
    return normalized
