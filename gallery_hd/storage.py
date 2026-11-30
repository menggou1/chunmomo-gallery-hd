import hashlib
import json
import os
import shutil
import socket
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

GIB = 1024 ** 3
CHUNK = 1024 ** 2
ASSET_LIMIT = 2 * GIB


class GalleryError(Exception):
    pass


class Budget:
    def __init__(self, directory, byte_limit, seconds, reserve=512 * CHUNK):
        self.directory = directory
        self.remaining = byte_limit
        self.reserve = reserve
        self.deadline = time.monotonic() + seconds
        self.check()

    def check(self, size=0):
        self.check_time()
        if size > self.remaining:
            raise GalleryError("所需容量超过本批写入预算。")
        if shutil.disk_usage(self.directory).free < size + self.reserve:
            raise GalleryError("磁盘空间不足，无法保留所需余量。")

    def check_time(self):
        if time.monotonic() >= self.deadline:
            raise GalleryError("处理时间预算已用尽。")

    def consume(self, size):
        self.check(size)
        self.remaining -= size


def regular_file(path):
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and not is_reparse(info)


def is_reparse(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def walk_files(root):
    pending = [root]
    visited = 0
    while pending:
        for path in pending.pop().iterdir():
            visited += 1
            if visited > 20_000:
                raise GalleryError("输入目录包含过多条目。")
            info = path.lstat()
            if is_reparse(info) or stat.S_ISLNK(info.st_mode):
                raise GalleryError("输入包含符号链接或重解析点。")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            elif stat.S_ISREG(info.st_mode):
                yield path
            else:
                raise GalleryError("输入包含非常规文件。")


def file_digest(path, budget=None):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK):
            if budget:
                budget.check()
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_json(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


@contextmanager
def process_lock(path):
    """OS-owned lock: a crashed process cannot leave a permanent stale lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if os.fstat(stream.fileno()).st_size == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise GalleryError("另一个队列进程正在运行，请稍后恢复。") from None
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


@contextmanager
def exclusive(path):
    with process_lock(path):
        yield
