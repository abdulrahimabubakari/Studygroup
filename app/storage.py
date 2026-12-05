"""Where uploaded photos live. Everything goes through this small interface, so
moving to cloud storage later (Day 11) means writing one more class, nothing else."""
import os
import re
import tempfile
from pathlib import Path

from app.config import settings

_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]*$")


class LocalStorage:
    def __init__(self, root) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        if not _KEY.match(key) or ".." in key:
            raise ValueError("bad storage key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("bad storage key")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent)  # write fully, then rename: no half-files
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def read(self, key: str) -> bytes | None:
        try:
            return self._path(key).read_bytes()
        except (FileNotFoundError, ValueError):
            return None

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink()
        except (FileNotFoundError, ValueError):
            pass


storage = LocalStorage(settings.upload_dir)
