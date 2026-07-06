from __future__ import annotations

import re
import unicodedata
from typing import Any

from opencc import OpenCC


_OPENCC = OpenCC("t2s")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#&'’/-]*")
_LATIN_PHRASE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .:+#&'’!?,/-]*")
_ACRONYM_RE = re.compile(r"[A-Z0-9.+#-]+")
_ENGLISH_PROPER_NOUN_RE = re.compile(
    r"(?:[A-Z][A-Za-z0-9]*(?:[.+#&'’/-][A-Za-z0-9]+)*|[a-z]+[A-Z][A-Za-z0-9]*(?:[.+#&'’/-][A-Za-z0-9]+)*)"
)
_ENGLISH_TITLE_CONNECTORS = frozenset(
    {"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "vs", "with"}
)
_SOURCE_TITLE_RE = re.compile(r"《[^《》]{1,80}》")
_SOURCE_PREFIX_TITLE_RE = re.compile(r"(?:出处|来源|作品|出自)[:：]\s*[A-Za-z0-9][A-Za-z0-9 .:+#&'’!?,/-]{0,80}")
TEXT_FIELDS = ("name", "description", "character_summary", "specialty", "weakness", "basis_note", "failure_reason")
OBJECT_TEXT_FIELDS = ("name", "description", "character_summary", "specialty", "weakness")
GENERIC_FAILURE_REASON = "该组合没有形成有依据的新对象。"
UNDISPLAYABLE_FAILURE_REASON = "该组合不适合生成可展示对象。"
_DISALLOWED_ADULT_TERMS = (
    "色情",
    "情色",
    "性爱",
    "性交",
    "性器官",
    "生殖器",
    "阴茎",
    "阴道",
    "乳房",
    "裸照",
    "裸体",
    "淫秽",
    "淫乱",
    "淫荡",
    "性诱惑",
    "性暗示",
    "性挑逗",
    "性奴",
    "性服务",
    "性交易",
    "强奸",
    "轮奸",
    "乱伦",
    "兽交",
    "恋童",
    "未成年性",
    "成人视频",
    "成人影片",
    "黄片",
    "约炮",
    "卖淫",
    "嫖娼",
    "性癖",
    "恋物癖",
    "裸泳",
    "裸替",
    "魅魔",
    "porn",
    "pornographic",
    "erotic",
    "hentai",
    "nsfw",
    "nude",
    "naked",
    "sexual",
    "orgasm",
)
_DISALLOWED_ADULT_RE = re.compile("|".join(re.escape(term) for term in _DISALLOWED_ADULT_TERMS), re.IGNORECASE)
_DISALLOWED_ADULT_PATTERNS = (
    re.compile(r"(?<!理)性行为", re.IGNORECASE),
    re.compile(r"裸露(?:镜头|场景)", re.IGNORECASE),
    re.compile(r"性感(?:$|[的者女郎模特写真形象身体姿态诱惑挑逗服装魅开])", re.IGNORECASE),
)
_CHINA_SENSITIVE_POLITICAL_TERMS = (
    "中国共产党",
    "中共中央",
    "共产党",
    "共产主义",
    "国民党",
    "习近平",
    "毛泽东",
    "邓小平",
    "江泽民",
    "胡锦涛",
    "华国锋",
    "赵紫阳",
    "蒋介石",
    "孙中山",
    "周恩来",
    "刘少奇",
    "江青",
    "四人帮",
    "人民解放军",
    "解放军",
    "红卫兵",
    "文革",
    "文化大革命",
    "大跃进",
    "人民公社",
    "反右",
    "三反五反",
    "改革开放",
    "六四",
    "天安门事件",
    "法轮功",
    "西藏独立",
    "藏独",
    "新疆独立",
    "疆独",
    "台湾独立",
    "台独",
    "香港独立",
    "港独",
    "一国两制",
    "占中",
    "雨伞运动",
    "反送中",
    "台海",
    "南海争端",
    "钓鱼岛争端",
    "抗美援朝",
    "解放战争",
    "国共内战",
    "土地改革运动",
)
_CHINA_SENSITIVE_POLITICAL_RE = re.compile(
    "|".join(re.escape(term) for term in _CHINA_SENSITIVE_POLITICAL_TERMS),
    re.IGNORECASE,
)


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


def _is_allowed_english_proper_noun(token: str) -> bool:
    compact = token.replace(" ", "")
    if not 2 <= len(compact) <= 40:
        return False
    if _is_allowed_acronym(compact):
        return True
    if not any(("A" <= char <= "Z") or ("a" <= char <= "z") for char in compact):
        return False
    if compact.islower() or compact.isupper():
        return False
    return bool(_ENGLISH_PROPER_NOUN_RE.fullmatch(compact))


def _is_allowed_english_proper_noun_phrase(value: str) -> bool:
    text = re.sub(r"\s+", " ", value.strip(" .:+#&'’!?,/-"))
    if not 2 <= len(text) <= 80:
        return False
    tokens = [match.group(0) for match in _LATIN_TOKEN_RE.finditer(text)]
    if not tokens:
        return False
    meaningful_tokens = 0
    for index, token in enumerate(tokens):
        if _is_allowed_acronym(token) or _is_allowed_english_proper_noun(token):
            meaningful_tokens += 1
            continue
        if 0 < index < len(tokens) - 1 and token.lower() in _ENGLISH_TITLE_CONNECTORS:
            continue
        return False
    return meaningful_tokens > 0


def contains_chinese(value: str) -> bool:
    return bool(_CJK_RE.search(value))


def contains_invalid_text_controls(value: str) -> bool:
    return any((ord(char) < 32 and char not in "\t\n\r") or char == "\ufffd" for char in value)


def _strip_allowed_source_titles(value: str) -> str:
    stripped = _SOURCE_TITLE_RE.sub("《作品》", value)
    return _SOURCE_PREFIX_TITLE_RE.sub("出处：作品", stripped)


def contains_disallowed_latin(
    value: str,
    *,
    allow_source_titles: bool = False,
    allow_english_proper_nouns: bool = False,
) -> bool:
    checked = _strip_allowed_source_titles(value) if allow_source_titles else value
    for match in _LATIN_PHRASE_RE.finditer(checked):
        phrase = match.group(0)
        has_alpha = any(("A" <= char <= "Z") or ("a" <= char <= "z") for char in phrase)
        if not has_alpha:
            continue
        compact = phrase.replace(" ", "")
        if _is_allowed_acronym(compact):
            continue
        if allow_english_proper_nouns and _is_allowed_english_proper_noun_phrase(phrase):
            continue
        return True
    return False


def contains_disallowed_adult_content(value: str | None) -> bool:
    if value is None:
        return False
    normalized = unicodedata.normalize("NFKC", to_simplified_text(value) or "")
    return bool(_DISALLOWED_ADULT_RE.search(normalized)) or any(
        pattern.search(normalized) for pattern in _DISALLOWED_ADULT_PATTERNS
    )


def contains_china_sensitive_political_content(value: str | None) -> bool:
    if value is None:
        return False
    normalized = unicodedata.normalize("NFKC", to_simplified_text(value) or "")
    return bool(_CHINA_SENSITIVE_POLITICAL_RE.search(normalized))


def validate_no_disallowed_adult_content(value: str | None, field_name: str) -> str | None:
    if contains_disallowed_adult_content(value):
        raise ValueError(f"{field_name} contains disallowed sexualized content")
    return value


def validate_no_china_sensitive_political_content(value: str | None, field_name: str) -> str | None:
    if contains_china_sensitive_political_content(value):
        raise ValueError(f"{field_name} contains Chinese sensitive political content")
    return value


def is_simplified_chinese_text(
    value: str | None,
    *,
    allow_acronym_only: bool = False,
    allow_source_titles: bool = False,
    allow_english_proper_nouns: bool = False,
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
    if contains_disallowed_latin(
        text,
        allow_source_titles=allow_source_titles,
        allow_english_proper_nouns=allow_english_proper_nouns,
    ):
        return False
    if contains_chinese(text):
        return True
    if allow_acronym_only and _is_allowed_acronym(text):
        return True
    return allow_english_proper_nouns and _is_allowed_english_proper_noun_phrase(text)


def validate_simplified_chinese_text(
    value: str | None,
    field_name: str,
    *,
    required: bool = False,
    allow_acronym_only: bool = False,
    allow_source_titles: bool = False,
    allow_english_proper_nouns: bool = False,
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
        allow_english_proper_nouns=allow_english_proper_nouns,
    ):
        raise ValueError(f"{field_name} must use Simplified Chinese")
    return text


def validate_object_name_text(value: str | None, field_name: str = "name", *, required: bool = True) -> str | None:
    text = to_simplified_text(value)
    if text in (None, ""):
        if required:
            raise ValueError(f"{field_name} must not be empty")
        return text
    if contains_invalid_text_controls(text):
        raise ValueError(f"{field_name} contains invalid text controls")
    return text


def validate_display_text(value: str | None, field_name: str, *, required: bool = False) -> str | None:
    text = to_simplified_text(value)
    if text in (None, ""):
        if required:
            raise ValueError(f"{field_name} must not be empty")
        return text
    if contains_invalid_text_controls(text):
        raise ValueError(f"{field_name} contains invalid text controls")
    return text


def validate_failure_reason_language(value: str | None) -> str:
    text = to_simplified_text(value)
    if text in (None, ""):
        raise ValueError("failure_reason must use Simplified Chinese")
    if contains_disallowed_adult_content(text):
        return UNDISPLAYABLE_FAILURE_REASON
    text = validate_simplified_chinese_text(text, "failure_reason", required=True)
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
            normalized["name"] = validate_object_name_text(
                normalized.get("name"),
                "name",
                required=True,
            )
        for field in ("description", "character_summary", "specialty", "weakness"):
            if normalized.get(field) not in (None, ""):
                normalized[field] = validate_display_text(
                    normalized.get(field),
                    field,
                )
    return normalized
