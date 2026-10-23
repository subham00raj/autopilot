"""Descriptor-relative file access. Reject symlinks and traversal at every component."""

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve(strict=True)
        self.protected: set[Path] = set()
        if not self.root.is_dir():
            raise ValueError("Workspace must be a directory")

    def relative(self, path: str) -> Path:
        requested = Path(path)
        if ".." in requested.parts:
            raise PermissionError("Path traversal is blocked")
        if requested.is_absolute():
            try:
                requested = requested.relative_to(self.root)
            except ValueError:
                raise PermissionError("Path is outside workspace") from None
        if any(p in {".git", ".env"} or p.startswith(".env.") for p in requested.parts):
            raise PermissionError("Repository metadata and environment secrets are protected")
        if requested.as_posix() in {".harness/config.toml", ".autopilot/config.toml"}:
            raise PermissionError("Permission configuration is protected")
        resolved = (self.root / requested).resolve()
        if resolved in self.protected:
            raise PermissionError("Runtime data files are protected")
        if not resolved.is_relative_to(self.root):
            raise PermissionError("Symlink escapes workspace")
        return requested

    @contextmanager
    def directory(self, path: str = ".", *, create: bool = False) -> Iterator[int]:
        relative = self.relative(path)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in relative.parts:
                if create:
                    try:
                        os.mkdir(part, dir_fd=fd)
                    except FileExistsError:
                        pass
                new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = new
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def open(self, path: str, *, write: bool = False) -> Iterator[IO[str]]:
        relative = self.relative(path)
        if not relative.name:
            raise ValueError("Expected a file")
        with self.directory(str(relative.parent), create=write) as parent:
            flags = (
                os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_WRONLY | os.O_CREAT if write else os.O_RDONLY)
            )
            fd = os.open(relative.name, flags, 0o600, dir_fd=parent)
            # Reject hard links before truncating: they can alias files outside the root.
            if os.fstat(fd).st_nlink != 1 or not stat.S_ISREG(os.fstat(fd).st_mode):
                os.close(fd)
                raise PermissionError("Hard-linked files are blocked")
            if write:
                os.ftruncate(fd, 0)
            with os.fdopen(fd, "w" if write else "r", encoding="utf-8") as file:
                yield file

    def read(self, path: str, limit: int) -> tuple[str, bool]:
        with self.open(path) as file:
            text = file.read(limit + 1)
        return text[:limit], len(text) > limit

    def write(self, path: str, content: str) -> None:
        with self.open(path, write=True) as file:
            file.write(content)

    def files(self, limit: int = 10000) -> list[str]:
        result = []
        for parent, directories, names in os.walk(self.root, followlinks=False):
            directories[:] = sorted(
                d
                for d in directories
                if d not in {".git", ".harness", ".autopilot", "node_modules", ".venv"}
                and not (Path(parent) / d).is_symlink()
            )
            for name in sorted(names):
                path = Path(parent) / name
                if path.is_symlink() or name == ".env" or name.startswith(".env."):
                    continue
                result.append(path.relative_to(self.root).as_posix())
                if len(result) >= limit:
                    return result
        return result
