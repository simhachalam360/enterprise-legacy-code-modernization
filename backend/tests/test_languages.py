import time

import pytest

from app.ingestion.languages import SAMPLE_BYTES, Language, detect_language

FIXED = b"000100 IDENTIFICATION DIVISION.\n"


@pytest.mark.parametrize(
    ("path", "content", "expected"),
    [
        ("a/PAY.CBL", b"", Language.COBOL),
        ("PAY.cob", b"", Language.COBOL),
        ("EMP.cpy", b"", Language.COPYBOOK),
        ("RUN.jcl", b"", Language.JCL),
        ("t.sql", b"", Language.SQL),
        ("MAP.bms", b"", Language.BMS),
        ("PAYROLL", FIXED, Language.COBOL),
        ("PAYROLL.txt", b"* note\n       id division.\n", Language.COBOL),
        ("free", b"identification division.\n", Language.COBOL),
        ("notes.txt", b"See the IDENTIFICATION DIVISION. It is first.", None),
        ("guide.md", FIXED, None),
        ("Main.java", b"class Main {}", None),
        ("PAY.cbl", b"\x7fELF\0\0", None),
    ],
)
def test_detect_language(path: str, content: bytes, expected: Language | None) -> None:
    assert detect_language(path, content) == expected


def test_detection_is_fast_on_hostile_content() -> None:
    start = time.perf_counter()
    for content in (b" " * SAMPLE_BYTES, b"\n" * SAMPLE_BYTES, b" \n" * (SAMPLE_BYTES // 2)):
        detect_language("x", content)
    assert time.perf_counter() - start < 1
