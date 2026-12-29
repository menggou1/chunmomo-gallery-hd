import bisect
import io
import os
import re
import struct
import unicodedata
import zlib
from contextlib import ExitStack, contextmanager
from pathlib import PureWindowsPath

import py7zr
from py7zr.io import Py7zIO, WriterFactory

from .storage import CHUNK, GalleryError, regular_file

MAGIC = b"7z\xbc\xaf'\x1c"
VOLUME = re.compile(r"(.+)\.(\d{3,6})$", flags=re.ASCII)
INVALID = re.compile(r'[<>:"|?*\x00-\x1f]')


def safe_parts(name):
    parts = name.replace("\\", "/").split("/")
    for part in parts:
        if (
            not part or part in {".", ".."} or INVALID.search(part)
            or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
            or len(part.encode("utf-16-le")) > 510
        ):
            raise GalleryError("压缩包或输入中含有不安全路径。")
    if len(parts) > 32 or len(name) > 1024:
        raise GalleryError("压缩包或输入中的路径过深或过长。")
    return tuple(parts)


def canonical(parts):
    return tuple(unicodedata.normalize("NFC", part).casefold() for part in parts)


def prefix(path, size):
    with path.open("rb") as stream:
        return stream.read(size)


def archive_parts(path):
    match = VOLUME.fullmatch(path.name)
    if not match:
        return [path]
    base, first = match.groups()
    if int(first) != 1:
        raise GalleryError("请选择首卷（例如 .001）。")
    numbered = []
    for part in path.parent.iterdir():
        candidate = VOLUME.fullmatch(part.name)
        if candidate and candidate[1].casefold() == base.casefold():
            if len(candidate[2]) != len(first) or not regular_file(part):
                raise GalleryError("分卷编号格式不一致或包含非常规文件。")
            numbered.append((int(candidate[2]), part))
            if len(numbered) > 256:
                raise GalleryError("分卷数量超过上限。")
    numbered.sort(key=lambda pair: pair[0])
    if [number for number, _ in numbered] != list(range(1, len(numbered) + 1)):
        raise GalleryError("分卷缺失或编号重复。")
    return [part for _, part in numbered]


class VolumeStream(io.RawIOBase):
    def __init__(self, streams):
        self.streams = streams
        self.ends = []
        self.position = 0
        end = 0
        for stream in streams:
            length = os.fstat(stream.fileno()).st_size
            if length == 0:
                raise GalleryError("分卷为空。")
            end += length
            self.ends.append(end)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.ends[-1]}[whence]
        if base + offset < 0:
            raise ValueError("negative seek")
        self.position = base + offset
        return self.position

    def readinto(self, buffer):
        index = bisect.bisect_right(self.ends, self.position)
        if index == len(self.ends):
            return 0
        stream = self.streams[index]
        start = self.ends[index - 1] if index else 0
        stream.seek(self.position - start)
        length = min(len(buffer), self.ends[index] - self.position)
        count = stream.readinto(memoryview(buffer)[:length])
        if count != length:
            raise GalleryError("读取过程中分卷大小发生变化。")
        self.position += count
        return count


@contextmanager
def open_archive(path):
    parts = archive_parts(path)
    with ExitStack() as stack:
        streams = [stack.enter_context(part.open("rb")) for part in parts]
        source = stack.enter_context(io.BufferedReader(VolumeStream(streams)))
        size = source.seek(0, io.SEEK_END)
        source.seek(0)
        header = source.read(32)
        if len(header) != 32 or not header.startswith(MAGIC):
            raise GalleryError("输入没有有效的 7z 文件签名。")
        start_crc, offset, header_size, next_crc = struct.unpack("<IQQI", header[8:])
        if zlib.crc32(header[12:]) != start_crc:
            raise GalleryError("7z 起始头校验失败。")
        if 32 + offset + header_size != size:
            raise GalleryError("7z 长度不符，压缩包可能截断或分卷缺失。")
        if header_size > 8 * CHUNK:
            raise GalleryError("7z 索引头超出大小限制。")
        source.seek(32 + offset)
        if zlib.crc32(source.read(header_size)) != next_crc:
            raise GalleryError("7z 索引头校验失败。")
        source.seek(0)
        yield source


class MemberWriter(Py7zIO):
    def __init__(self, stream, limit, budget, on_write):
        self.stream = stream
        self.limit = limit
        self.budget = budget
        self.on_write = on_write

    def write(self, data):
        if self.stream.tell() + len(data) > self.limit:
            raise GalleryError("实际解包字节数超过成员声明值。")
        self.budget.consume(len(data))
        written = self.stream.write(data)
        self.on_write(written)
        return written

    def read(self, size=None):
        return self.stream.read(-1 if size is None else size)

    def seek(self, offset, whence=0):
        return self.stream.seek(offset, whence)

    def flush(self):
        self.stream.flush()

    def size(self):
        return os.fstat(self.stream.fileno()).st_size

    def close(self):
        self.stream.close()


class MemberFactory(WriterFactory):
    def __init__(self, members, budget, stack, archive, total):
        self.members = members
        self.budget = budget
        self.stack = stack
        self.archive = archive
        self.total = total
        self.written = 0

    def create(self, name):
        if name not in self.members:
            raise GalleryError("解包路径与预检不一致。")
        path, size = self.members[name]
        path.parent.mkdir(parents=True, exist_ok=True)
        def report(count):
            self.written += count
            self.budget.progress.update(self.written, self.total, name=f"{self.archive} / {path.name}", unit="B")

        return MemberWriter(self.stack.enter_context(path.open("x+b", buffering=0)), size, self.budget, report)


def extract_archive(path, target, password, budget):
    budget.progress.phase("读取压缩包目录", path.name)
    try:
        with open_archive(path) as source, py7zr.SevenZipFile(source, password=password) as archive:
            entries = archive.list()
            if len(entries) > 20_000:
                raise GalleryError("压缩包条目数超过上限。")
            seen = {}
            members = {}
            for entry in entries:
                parts = safe_parts(entry.filename)
                if not (entry.is_directory or entry.is_file) or entry.is_symlink:
                    raise GalleryError("压缩包包含链接或非常规文件。")
                key = canonical(parts)
                if key in seen:
                    raise GalleryError("压缩包路径重复或存在大小写冲突。")
                seen[key] = (parts, entry.is_directory)
                if entry.is_file:
                    name = target.joinpath(*parts)
                    members[name.as_posix()] = (name, entry.uncompressed)
            directories = {}
            for key, (parts, _) in seen.items():
                for depth in range(1, len(key)):
                    parent = key[:depth]
                    expected = (parts[:depth], True)
                    if seen.get(parent, expected) != expected or directories.setdefault(parent, expected) != expected:
                        raise GalleryError("压缩包的父目录路径冲突。")
            total = sum(size for _, size in members.values())
            budget.check(total)
            budget.progress.phase("解压压缩包", path.name)
            with ExitStack() as stack:
                archive.extractall(path=target, factory=MemberFactory(members, budget, stack, path.name, total))
            budget.progress.phase("检查解压结果", path.name)
            for output, size in members.values():
                budget.check_time()
                if not output.is_file() or output.stat().st_size != size:
                    raise GalleryError("解包结果与成员大小不一致。")
    except GalleryError:
        raise
    except Exception as error:
        raise GalleryError(f"7z 读取或解包失败（{type(error).__name__}）。请核对密码、分卷和完整性。") from None
