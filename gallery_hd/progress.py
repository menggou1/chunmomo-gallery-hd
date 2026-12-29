"""Human-readable CLI status, independent of the JSON result stream."""
import sys
import threading
import time

INTERVAL = 5


def notice(message):
    print(message, file=sys.stderr, flush=True)


class Progress:
    def __init__(self):
        self.start = time.monotonic()
        self.lock = threading.Lock()
        self.changed = threading.Event()
        self.budget = None
        self.task = ""
        self.stage = ""
        self.detail = ""
        self.since = self.start
        self.last = self.start
        self.free = None

    def emit(self):
        now = time.monotonic()
        parts = [self.task, self.stage, self.detail, f"已运行 {now - self.start:.1f} 秒"]
        if self.budget:
            parts.append(f"写入预算剩余 {self.budget.remaining / 1024**3:.2f} GiB")
        if self.free is not None:
            parts.append(f"磁盘可用 {self.free / 1024**3:.2f} GiB")
        notice(" | ".join(part for part in parts if part))
        self.last = now

    def phase(self, stage, name=""):
        with self.lock:
            self.stage, self.detail = stage, name
            self.since = time.monotonic()
            self.emit()

    def update(self, done, total=None, *, name="", unit="项", transfer=False):
        with self.lock:
            if unit == "B":
                amount = f"{done / 1024**2:.1f} MiB"
                if total is not None:
                    amount += f"/{total / 1024**2:.1f} MiB"
            else:
                amount = f"{done}/{total} {unit}" if total is not None else f"{done} {unit}"
            if total:
                amount += f"（{100 * done / total:.1f}%）"
            if transfer and done:
                speed = done / max(.01, time.monotonic() - self.since)
                amount += f"，{speed / 1024**2:.2f} MiB/s"
                if total is not None and done <= total:
                    amount += f"，预计剩余 {(total - done) / speed:.0f} 秒"
            self.detail = " | ".join(filter(None, (name, amount)))
            if time.monotonic() - self.last >= 1 or (total is not None and done == total):
                self.emit()

    def heartbeat(self):
        while not self.changed.wait(1):
            with self.lock:
                if time.monotonic() - self.last >= INTERVAL:
                    self.emit()

    def __enter__(self):
        self.thread = threading.Thread(target=self.heartbeat, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.changed.set()
        self.thread.join(timeout=1)


class SilentProgress:
    def phase(self, *args):
        pass

    def update(self, *args, **kwargs):
        pass

    def __setattr__(self, name, value):
        pass


SILENT = SilentProgress()
