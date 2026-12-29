"""Hides likely secrets before code is sent to an external AI service.

This is a safety net based on names and known formats. It cannot find every secret.
"""

import re

MASK = "[REDACTED]"

_SENSITIVE_NAME = re.compile(
    r"PASSWORD|PASSWD|PASSPHRASE|\bPWD\b|-PWD|PWD-|SECRET|TOKEN|API[-_]?KEY|CREDENTIAL"
    r"|IDENTIFIED\s+BY",
    re.IGNORECASE,
)
# Program and copybook names are needed for the graph.
_LITERAL = re.compile(r"""(?P<keep>\b(?:CALL|COPY)\s+)?(?P<text>"[^"\n]*"|'[^'\n]*')""", re.I)
_KNOWN_FORMATS = [
    re.compile(r"(?<=://)[^\s/:@'\"]+:[^\s/@'\"]+(?=@)"),  # user:password@host
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\b(?:sk-|ghp_|github_pat_|xox[abp]-)[A-Za-z0-9_-]{16,}"),
    re.compile(r"\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]+"),
]
_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_KEY_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")


def redact(lines: list[str]) -> list[str]:
    """Return the same number of lines, so that line numbers stay valid."""
    result = []
    in_key = False
    previous_sensitive = False
    for line in lines:
        if in_key or _KEY_BEGIN.search(line):
            in_key = not _KEY_END.search(line)
            result.append(MASK)
            continue
        sensitive = bool(_SENSITIVE_NAME.search(line))
        # The value can stand on the line after the name.
        if sensitive or previous_sensitive:
            line = _LITERAL.sub(_mask_literal, line)
        for pattern in _KNOWN_FORMATS:
            line = pattern.sub(MASK, line)
        previous_sensitive = sensitive
        result.append(line)
    return result


def _mask_literal(match: re.Match[str]) -> str:
    if match["keep"]:
        return match[0]
    quote = match["text"][0]
    return f"{quote}{MASK}{quote}"
