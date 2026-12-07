"""Placeholder checks: a translation must carry the same {name}/%s
placeholders, <tags> and line breaks as its source, or the program using
the file breaks."""
import re
from collections import Counter

_TOKEN = re.compile(r"\{[^{}\s]*\}|%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?[sdifuxXc]|</?[A-Za-z][^<>]*>|\n")


def placeholders_match(source: str, target: str) -> bool:
    """True when ``target`` holds exactly the tokens of ``source``, in any order."""
    return Counter(_TOKEN.findall(source or "")) == Counter(_TOKEN.findall(target or ""))


def repair_placeholder_case(source: str, target: str) -> str:
    """Give back a placeholder the model only re-cased ({auth_help} for
    {AUTH_HELP}). Anything else is left for placeholders_match to flag."""
    known = set(_TOKEN.findall(source or ""))
    by_lower = {}
    for tok in known:
        by_lower.setdefault(tok.lower(), []).append(tok)

    def fix(m):
        tok = m.group(0)
        match = by_lower.get(tok.lower(), [])
        return match[0] if tok not in known and len(match) == 1 else tok

    return _TOKEN.sub(fix, target or "")
