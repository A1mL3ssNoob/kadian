"""Two-language output. Every message is written in English and Chinese side by side:

    print(tr("3 cuts are late", "3 个切点晚了"))

The language comes from --lang, then KADIAN_LANG, then the system locale; English otherwise.
"""
from __future__ import annotations

import locale
import os

_lang: str | None = None


def detect() -> str:
    env = os.environ.get("KADIAN_LANG", "").strip().lower()
    if env.startswith("zh"):
        return "zh"
    if env.startswith("en"):
        return "en"
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(key, "").lower()
        if v:
            return "zh" if v.startswith("zh") else "en"
    try:
        loc = (locale.getlocale()[0] or "").lower()
    except (ValueError, TypeError):
        loc = ""
    return "zh" if loc.startswith("zh") or "chinese" in loc else "en"


def set_lang(lang: str | None) -> None:
    global _lang
    _lang = lang if lang in ("en", "zh") else None


def lang() -> str:
    global _lang
    if _lang is None:
        _lang = detect()
    return _lang


def tr(en: str, zh: str) -> str:
    return zh if lang() == "zh" else en
