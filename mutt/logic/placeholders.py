"""Placeholder checks: a translation must carry the same {name}/%s
placeholders as its source, or the program using the file breaks."""
import re
from collections import Counter

_PLACEHOLDER = re.compile(r"\{[^{}\s]*\}|%(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?[sdifuxXc]")


def placeholders_match(source: str, target: str) -> bool:
    """True when ``target`` holds exactly the placeholders of ``source``, in any order."""
    return Counter(_PLACEHOLDER.findall(source or "")) == Counter(_PLACEHOLDER.findall(target or ""))
