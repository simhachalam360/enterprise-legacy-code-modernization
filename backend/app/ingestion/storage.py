"""Folders for uploaded code: <root>/<project id>/<upload key>/."""

import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

ARCHIVE_NAME = "archive.zip"


class Storage:
    def __init__(self, root: Path) -> None:
        # The prefix lifts the 260-character path limit on Windows.
        self.root = Path(f"\\\\?\\{root}") if os.name == "nt" else root

    def upload_dir(self, project_id: int, upload_key: str) -> Path:
        return self.root / str(project_id) / upload_key

    def archive(self, project_id: int, upload_key: str) -> Path:
        return self.upload_dir(project_id, upload_key) / ARCHIVE_NAME

    def source_file(self, project_id: int, source_dir: str, path: str) -> Path:
        return self.root.joinpath(str(project_id), *source_dir.split("/"), *path.split("/"))

    def remove_upload(self, project_id: int, upload_key: str) -> None:
        remove_tree(self.upload_dir(project_id, upload_key))
        try:
            (self.root / str(project_id)).rmdir()
        except OSError:
            pass  # still holds other uploads, or is already gone


def remove_tree(path: Path) -> None:
    """Delete a folder. A failure is logged because the caller's work is already done."""
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError:
        logger.exception("Could not delete %s; remove it manually", path)
