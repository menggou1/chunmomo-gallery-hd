import errno
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .progress import SILENT

GIB = 1024 ** 3
CHUNK = 1024 ** 2
ASSET_LIMIT = 2 * GIB


class GalleryError(Exception):
    pass


class Budget:
    def __init__(self, directory, byte_limit, seconds, reserve=512 * CHUNK, *, progress=SILENT, deadline=None):
        self.directory = directory
        self.remaining = byte_limit
        self.reserve = reserve
        self.deadline = deadline if deadline is not None else time.monotonic() + seconds
        self.progress = progress
        progress.budget = self
        self.check()

    def check(self, size=0, *, directory=None):
        self.check_time()
        if size > self.remaining:
            raise GalleryError("所需容量超过本批写入预算。")
        free = shutil.disk_usage(directory if directory is not None else self.directory).free
        self.progress.free = free
        if free < size + self.reserve:
            raise GalleryError("磁盘空间不足，无法保留所需余量。")

    def check_time(self):
        self.timeout()

    def timeout(self, maximum=30):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise GalleryError("处理时间预算已用尽。")
        return min(maximum, remaining)

    def consume(self, size, *, directory=None):
        self.check(size, directory=directory)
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


def file_digest(path, budget=None, *, report=False):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        total = os.fstat(stream.fileno()).st_size if report else None
        while chunk := stream.read(CHUNK):
            if budget:
                budget.check()
            size += len(chunk)
            digest.update(chunk)
            if report:
                budget.progress.update(size, total, name=path.name, unit="B")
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
def process_lock(path, budget=None, *, wait=None):
    """OS-owned lock: a crashed process cannot leave a permanent stale lock."""
    progress = budget.progress if budget else SILENT
    wait = (20 if budget else 0) if wait is None else wait
    start = time.monotonic()
    last = start
    progress.phase("获取进程锁", path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Windows permits locking a byte beyond EOF. Keep byte zero as the same
    # lock region used by older clients, and put advisory owner data after it.
    with os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR, 0o600), "r+b", buffering=0) as stream:
        while True:
            if budget:
                budget.check_time()
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                busy = {errno.EACCES, errno.EAGAIN} if os.name == "nt" else {errno.EAGAIN, errno.EWOULDBLOCK}
                if error.errno not in busy:
                    raise GalleryError("无法获取进程锁，请检查工作目录权限及磁盘。") from None
                now = time.monotonic()
                if now - start >= wait:
                    raise GalleryError(f"进程锁 {path.name} 仍被占用，已等待 {now - start:.1f} 秒。"
                                       "请等待现有操作结束或在其终端按 Ctrl+C，再重试。") from None
                if last == start or now - last >= 4:
                    stream.seek(1)
                    try:
                        owner = stream.read(24).strip()
                    except OSError:
                        owner = b""
                    record = f"；最近登记 PID {int(owner)}（参考）" if owner.isdigit() else ""
                    progress.phase("进程锁被占用", f"{path.name}，已等待 {now - start:.1f} 秒{record}")
                    last = now
                remaining = min(.2, wait - (now - start))
                time.sleep(budget.timeout(remaining) if budget else remaining)
        try:
            stream.seek(1)
            stale = stream.read(24).strip().isdigit()
            stream.seek(1)
            stream.write(str(os.getpid()).encode("ascii"))
            stream.truncate()
            progress.phase("已获得进程锁并接管遗留记录" if stale else "已获得进程锁", path.name)
            yield
        finally:
            # Closing the descriptor releases the OS lock, including on error.
            stream.truncate(1)


@contextmanager
def exclusive(path, budget=None):
    with process_lock(path, budget):
        yield
