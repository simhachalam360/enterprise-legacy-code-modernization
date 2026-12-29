"""Safe reading of untrusted ZIP files.

Every entry is checked before anything is written. One bad entry rejects the whole archive.
"""

import hashlib
import stat
import struct
import unicodedata
import zipfile
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.config import MEGABYTE, Settings
from app.errors import AppError, TooLargeError
from app.ingestion.languages import SAMPLE_BYTES, Language, detect_language, is_binary

CHUNK_BYTES = 1024 * 1024
MAX_PATH_LENGTH = 1000  # size of source_files.path
MAX_NAME_BYTES = 255  # limit of common file systems

_ENCRYPTED = 0x1
_FORBIDDEN_CHARACTERS = frozenset('<>:"|?*')
_WINDOWS_DEVICES = frozenset(
    ["CON", "PRN", "AUX", "NUL"] + [f"{name}{n}" for name in ("COM", "LPT") for n in range(1, 10)]
)

_END_RECORD = struct.Struct("<4s4H2LH")
_END_SIGNATURE = b"PK\x05\x06"
_ZIP64_LOCATOR_SIGNATURE = b"PK\x06\x07"
_ZIP64_LOCATOR_BYTES = 20
_MAX_COMMENT_BYTES = 65535
_MAX_DIRECTORY_BYTES_PER_FILE = 512


class ArchiveError(AppError):
    """The archive is damaged, unsafe or not useful."""


class ArchiveTooLargeError(ArchiveError, TooLargeError):
    status_code = 413


@dataclass(frozen=True)
class ArchiveLimits:
    files: int
    total_bytes: int
    file_bytes: int

    @classmethod
    def from_settings(cls, settings: Settings) -> ArchiveLimits:
        return cls(
            files=settings.max_archive_files,
            total_bytes=settings.max_extracted_mb * MEGABYTE,
            file_bytes=settings.max_source_file_mb * MEGABYTE,
        )


@dataclass(frozen=True)
class ExtractedFile:
    path: str
    size_bytes: int
    sha256: str
    line_count: int
    language: Language | None


def check_archive(file: BinaryIO, limits: ArchiveLimits) -> None:
    """Raise ArchiveError unless every entry is safe to extract."""
    with _open(file, limits) as archive:
        _check_entries(archive, limits)


def extract_archive(
    file: BinaryIO,
    target: Path,
    limits: ArchiveLimits,
    on_progress: Callable[[int], None],
) -> list[ExtractedFile]:
    """Extract into the new folder `target` and describe each file.

    `on_progress` receives the percentage of bytes written, after every chunk.
    """
    target.mkdir(parents=True)
    with _open(file, limits) as archive:
        entries = _check_entries(archive, limits)
        expected = sum(info.file_size for _, info in entries) or 1
        written = 0

        def count(size: int) -> None:
            nonlocal written
            written += size
            # The sizes in the ZIP directory are only claims, so count real bytes too.
            if written > limits.total_bytes:
                raise ArchiveTooLargeError("The extracted files are too large.")
            on_progress(min(100, written * 100 // expected))

        return [_extract_file(archive, info, path, target, count) for path, info in entries]


@contextmanager
def _open(file: BinaryIO, limits: ArchiveLimits) -> Iterator[zipfile.ZipFile]:
    try:
        _check_directory_size(file, limits)
        with zipfile.ZipFile(file) as archive:
            yield archive
    except (
        zipfile.BadZipFile,
        zlib.error,
        struct.error,
        EOFError,
        NotImplementedError,
        ValueError,
    ) as error:
        raise ArchiveError("The file is not a valid ZIP archive, or it is damaged.") from error


def _check_directory_size(file: BinaryIO, limits: ArchiveLimits) -> None:
    """Limit the entry list before zipfile loads all of it into memory.

    The end record is located in the same way as in the zipfile module.
    """
    size = file.seek(0, 2)
    start = max(size - _MAX_COMMENT_BYTES - _END_RECORD.size - _ZIP64_LOCATOR_BYTES, 0)
    file.seek(start)
    tail = file.read()
    last = tail[-_END_RECORD.size :]
    if last.startswith(_END_SIGNATURE) and last.endswith(b"\0\0"):
        position = len(tail) - _END_RECORD.size
    else:
        position = tail.rfind(_END_SIGNATURE)
    if position < 0:
        raise zipfile.BadZipFile("No end record")

    locator = max(position - _ZIP64_LOCATOR_BYTES, 0)
    if tail[locator:position].startswith(_ZIP64_LOCATOR_SIGNATURE):
        raise ArchiveError("ZIP64 archives are not supported. Create a standard ZIP file.")
    directory_bytes = _END_RECORD.unpack_from(tail, position)[5]
    if directory_bytes > max(limits.files * _MAX_DIRECTORY_BYTES_PER_FILE, CHUNK_BYTES):
        raise ArchiveTooLargeError(f"The archive may contain at most {limits.files} entries.")


def _check_entries(
    archive: zipfile.ZipFile, limits: ArchiveLimits
) -> list[tuple[str, zipfile.ZipInfo]]:
    infos = archive.infolist()
    if len(infos) > limits.files:
        raise ArchiveTooLargeError(f"The archive may contain at most {limits.files} entries.")

    files: dict[str, tuple[str, zipfile.ZipInfo]] = {}
    folders: set[str] = set()
    total = 0
    for info in infos:
        path = _safe_path(info.orig_filename)
        shown = _shown(path)
        _check_entry_type(info, shown)
        # Windows and macOS treat names that differ only in case as the same file.
        key = unicodedata.normalize("NFC", path).casefold()
        parts = key.split("/")
        folders.update("/".join(parts[:n]) for n in range(1, len(parts)))
        if _is_folder(info):
            folders.add(key)
            continue
        if key in files:
            raise ArchiveError(f"The archive contains the same file name twice: {shown}")
        if info.file_size > limits.file_bytes:
            raise ArchiveTooLargeError(
                f"A file is larger than {limits.file_bytes // MEGABYTE} MB: {shown}"
            )
        total += info.file_size
        files[key] = (path, info)

    if total > limits.total_bytes:
        raise ArchiveTooLargeError(
            f"The extracted files are larger than {limits.total_bytes // MEGABYTE} MB."
        )
    for key in files.keys() & folders:
        raise ArchiveError(f"A name is used for a file and a folder: {_shown(files[key][0])}")
    entries = [entry for entry in files.values() if not _is_system_file(entry[0])]
    if not entries:
        raise ArchiveError("The archive contains no files.")
    return entries


def _safe_path(name: str) -> str:
    """Return a relative path with forward slashes that is valid on every system."""
    shown = _shown(name)
    # Some Windows tools write backslashes.
    normalized = name.replace("\\", "/")
    if normalized.startswith("/"):
        raise ArchiveError(f"Absolute paths are not allowed: {shown}")
    parts = [part for part in normalized.removesuffix("/").split("/") if part != "."]
    for part in parts:
        if part == "..":
            raise ArchiveError(f"Paths may not leave the project folder: {shown}")
        if (
            not part
            or part[-1] in ". "
            or any(ord(c) < 32 or ord(c) == 127 or c in _FORBIDDEN_CHARACTERS for c in part)
            or part.split(".")[0].rstrip().upper() in _WINDOWS_DEVICES
            or len(part.encode()) > MAX_NAME_BYTES
        ):
            raise ArchiveError(f"The archive contains an unsafe file name: {shown}")
    path = "/".join(parts)
    if len(path) > MAX_PATH_LENGTH:
        raise ArchiveError(f"The archive contains a path that is too long: {shown}")
    return path


def _check_entry_type(info: zipfile.ZipInfo, shown: str) -> None:
    file_type = stat.S_IFMT(info.external_attr >> 16)
    if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise ArchiveError(f"Links and special files are not allowed: {shown}")
    if info.flag_bits & _ENCRYPTED:
        raise ArchiveError("Password-protected archives are not supported.")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ArchiveError(f"The compression method is not supported: {shown}")


def _is_folder(info: zipfile.ZipInfo) -> bool:
    return info.orig_filename.endswith(("/", "\\"))


def _is_system_file(path: str) -> bool:
    """Files that macOS and Windows add on their own."""
    parts = path.split("/")
    return parts[0] == "__MACOSX" or parts[-1] in (".DS_Store", "Thumbs.db")


def _shown(name: str) -> str:
    """A short form without control characters, for messages and logs."""
    return ascii(name[:100])


def _extract_file(
    archive: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    path: str,
    target: Path,
    count: Callable[[int], None],
) -> ExtractedFile:
    destination = target.joinpath(*path.split("/"))
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = newlines = 0
    sample = b""
    last_byte = b""
    # Mode "x" never overwrites. Permissions stored in the archive are ignored.
    with archive.open(info) as source, destination.open("xb") as output:
        while chunk := source.read(CHUNK_BYTES):
            count(len(chunk))
            output.write(chunk)
            digest.update(chunk)
            sample += chunk[: SAMPLE_BYTES - len(sample)]
            size += len(chunk)
            newlines += chunk.count(b"\n")
            last_byte = chunk[-1:]
    if size != info.file_size:
        raise zipfile.BadZipFile("Wrong file size")

    lines = newlines + (last_byte not in (b"", b"\n"))
    return ExtractedFile(
        path=path,
        size_bytes=size,
        sha256=digest.hexdigest(),
        line_count=0 if is_binary(sample) else lines,
        language=detect_language(path, sample),
    )
