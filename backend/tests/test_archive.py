import hashlib
import io
import stat
import struct
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from app.ingestion.archive import (
    ArchiveError,
    ArchiveLimits,
    ArchiveTooLargeError,
    ExtractedFile,
    check_archive,
    extract_archive,
)

MakeZip = Callable[[dict[str, bytes]], bytes]
LIMITS = ArchiveLimits(files=100, total_bytes=5_000_000, file_bytes=3_000_000)


def check(data: bytes, limits: ArchiveLimits = LIMITS) -> None:
    check_archive(io.BytesIO(data), limits)


def extract(data: bytes, target: Path, limits: ArchiveLimits = LIMITS) -> list[ExtractedFile]:
    return extract_archive(io.BytesIO(data), target, limits, lambda _progress: None)


def zip_with(info: zipfile.ZipInfo, content: bytes = b"x") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(info, content)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "name",
    [
        "../evil.cbl",
        "a/../../evil.cbl",
        "a/..",
        "..\\evil.cbl",
        "a\\..\\..\\evil.cbl",
        "/etc/passwd",
        "\\\\server\\share\\evil.cbl",
        "C:\\evil.cbl",
        "C:evil.cbl",
        "file.cbl:stream",
        "a//b.cbl",
        "NUL",
        "src/con.cbl",
        "a./b.cbl",
        "a.cbl ",
        "... /x",
        "a\nb.cbl",
        "a\0.cbl",
        "é" * 200,
        "/".join(["folder"] * 200),
    ],
)
def test_unsafe_names_are_rejected(name: str, make_zip: MakeZip, tmp_path: Path) -> None:
    data = make_zip({"ok.cbl": b"x", name: b"evil"})
    with pytest.raises(ArchiveError):
        check(data)
    with pytest.raises(ArchiveError):
        extract(data, tmp_path / "out")
    # Nothing was written, inside or outside the target folder.
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []


@pytest.mark.parametrize("file_type", [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFBLK])
def test_links_and_special_files_are_rejected(file_type: int) -> None:
    info = zipfile.ZipInfo("link.cbl")
    info.create_system = 3
    info.external_attr = (file_type | 0o777) << 16
    with pytest.raises(ArchiveError, match="Links"):
        check(zip_with(info, b"/etc/passwd"))


@pytest.mark.parametrize(
    "names", [("A.cbl", "a.CBL"), ("a", "a/b.cbl"), ("a/b.cbl", "A"), ("x/a.cbl", "x\\a.cbl")]
)
def test_conflicting_names_are_rejected(names: tuple[str, str], make_zip: MakeZip) -> None:
    with pytest.raises(ArchiveError):
        check(make_zip(dict.fromkeys(names, b"x")))


def test_size_and_count_limits(make_zip: MakeZip) -> None:
    with pytest.raises(ArchiveTooLargeError, match="at most 100"):
        check(make_zip({f"{n}.cbl": b"" for n in range(101)}))
    with pytest.raises(ArchiveTooLargeError, match="A file is larger"):
        check(make_zip({"bomb.cbl": b"\0" * 3_000_001}))
    with pytest.raises(ArchiveTooLargeError, match="extracted files are larger"):
        check(make_zip({"a.cbl": b"\0" * 2_900_000, "b.cbl": b"\0" * 2_900_000}))


def test_huge_directory_is_rejected_before_it_is_loaded(
    make_zip: MakeZip, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = make_zip({f"{n:0200}.cbl": b"" for n in range(5000)})
    monkeypatch.setattr(zipfile, "ZipFile", None)  # would fail if it were used
    with pytest.raises(ArchiveTooLargeError):
        check(data)


def test_false_size_is_detected(make_zip: MakeZip, tmp_path: Path) -> None:
    """A bomb that claims to be small may not write more than it claims."""
    data = make_zip({"a.cbl": b"A" * 1_000_000}).replace(
        struct.pack("<L", 1_000_000), struct.pack("<L", 10)
    )
    check(data)
    with pytest.raises(ArchiveError, match="damaged"):
        extract(data, tmp_path / "out")
    written = tmp_path / "out" / "a.cbl"
    assert written.stat().st_size <= 10


def test_damaged_content_is_detected(tmp_path: Path) -> None:
    data = zip_with(zipfile.ZipInfo("a.cbl"), b"MOVE A TO B").replace(b"MOVE A", b"MOVE X")
    with pytest.raises(ArchiveError, match="damaged"):
        extract(data, tmp_path / "out")


def test_encrypted_and_unusual_compression_are_rejected(make_zip: MakeZip) -> None:
    data = bytearray(make_zip({"a.cbl": b"x"}))
    data[data.index(b"PK\x01\x02") + 8] |= 1
    with pytest.raises(ArchiveError, match="Password"):
        check(bytes(data))
    info = zipfile.ZipInfo("a.cbl")
    info.compress_type = zipfile.ZIP_LZMA
    with pytest.raises(ArchiveError, match="compression"):
        check(zip_with(info))


@pytest.mark.parametrize("data", [b"", b"PK", b"not a zip" * 100, b"PK\x05\x06" + b"\xff" * 18])
def test_invalid_files_are_rejected(data: bytes) -> None:
    with pytest.raises(ArchiveError):
        check(data)


def test_empty_archive_is_rejected(make_zip: MakeZip) -> None:
    for files in ({}, {"folder/": b""}, {"__MACOSX/a": b"x"}):
        with pytest.raises(ArchiveError, match="no files"):
            check(make_zip(files))


def test_extracts_and_describes_files(make_zip: MakeZip, tmp_path: Path) -> None:
    long_name = "/".join(["folder-with-a-long-name"] * 14) + "/L.cbl"
    contents = {
        "src/": b"",
        "src\\A.cbl": b"one\r\ntwo\r\n",
        "./B.cbl": b"one\ntwo",
        "empty.cbl": b"",
        "tool.exe": b"MZ\0\n\n",
        ".DS_Store": b"x",
        long_name: b"x\n",
    }
    root = Path(f"\\\\?\\{tmp_path}") if tmp_path.drive else tmp_path
    files = {f.path: f for f in extract(make_zip(contents), root / "out")}

    assert {path: file.line_count for path, file in files.items()} == {
        "src/A.cbl": 2,
        "B.cbl": 2,
        "empty.cbl": 0,
        "tool.exe": 0,
        long_name: 1,
    }
    assert files["B.cbl"].sha256 == hashlib.sha256(b"one\ntwo").hexdigest()
    assert files["B.cbl"].size_bytes == 7
    assert (root / "out" / "src" / "A.cbl").read_bytes() == b"one\r\ntwo\r\n"
