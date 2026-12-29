"""Language detection by file extension, then by content for unknown extensions."""

import re
from enum import StrEnum
from pathlib import PurePosixPath


class Language(StrEnum):
    COBOL = "cobol"
    COPYBOOK = "copybook"
    JCL = "jcl"
    SQL = "sql"
    BMS = "bms"


COBOL_LANGUAGES = frozenset({Language.COBOL, Language.COPYBOOK})
SAMPLE_BYTES = 64 * 1024

_BY_EXTENSION = {
    ".cbl": Language.COBOL,
    ".cob": Language.COBOL,
    ".cobol": Language.COBOL,
    ".pco": Language.COBOL,
    ".cpy": Language.COPYBOOK,
    ".copy": Language.COPYBOOK,
    ".jcl": Language.JCL,
    ".prc": Language.JCL,
    ".proc": Language.JCL,
    ".sql": Language.SQL,
    ".ddl": Language.SQL,
    ".bms": Language.BMS,
}
# Mainframe exports often have no extension, or .txt.
_CHECK_CONTENT = frozenset({"", ".txt", ".src"})
# Columns 1-6 may hold a sequence number and column 7 an indicator.
_COBOL_HEADER = re.compile(
    rb"^(?:.{6} )?[ \t]{0,60}(?:IDENTIFICATION|ID)[ \t]{1,60}DIVISION[ \t]{0,60}\.",
    re.IGNORECASE | re.MULTILINE,
)


def is_binary(sample: bytes) -> bool:
    return b"\0" in sample


def detect_language(path: str, sample: bytes) -> Language | None:
    if is_binary(sample):
        return None
    extension = PurePosixPath(path).suffix.lower()
    if extension in _CHECK_CONTENT and _COBOL_HEADER.search(sample):
        return Language.COBOL
    return _BY_EXTENSION.get(extension)
