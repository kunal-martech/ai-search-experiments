"""Escaping helpers for Markdown, HTML and CSV output."""
import html
import re

_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|~&])")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
CSV_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


def clean(text):
    """Collapse whitespace and drop control characters."""
    return re.sub(r"\s+", " ", _CTRL.sub("", str(text))).strip()


def md(text):
    """Escape text for inline Markdown (also safe inside table cells)."""
    t = _MD_SPECIAL.sub(r"\\\1", clean(text))
    return re.sub(r"^([#+\-!])", r"\\\1", t)


def h(text):
    """Escape text for HTML."""
    return html.escape(clean(text), quote=True)


def csv_cell(value):
    """Neutralise spreadsheet formulas: prefix a quote when a text cell starts with a formula char."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    raw = str(value)
    s = _CTRL.sub("", raw)
    if raw.startswith(CSV_DANGEROUS) or s.startswith(CSV_DANGEROUS):
        return "'" + s
    return s
