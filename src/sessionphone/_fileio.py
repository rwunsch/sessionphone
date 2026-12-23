"""os.open flags and pread/pwrite that run on Windows too, with no import of
sessionplatform at load time (see _private: a bare python3 runs the light
modules). The flags are sessionplatform.fileio's, read from os directly;
pread/pwrite are sessionplatform.fileio's when it is there, else os's."""

from __future__ import annotations

import os

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
NONBLOCK = getattr(os, "O_NONBLOCK", 0)
BINARY = getattr(os, "O_BINARY", 0)


def pread(fd: int, n: int, offset: int) -> bytes:
    try:
        from sessionplatform import fileio
    except ImportError:
        return os.pread(fd, n, offset)
    return fileio.pread(fd, n, offset)


def pwrite(fd: int, data: bytes, offset: int) -> int:
    try:
        from sessionplatform import fileio
    except ImportError:
        return os.pwrite(fd, data, offset)
    return fileio.pwrite(fd, data, offset)
