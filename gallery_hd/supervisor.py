"""Enforce a CLI wall-clock deadline even inside uninterruptible library calls."""
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager, nullcontext

from .progress import notice


@contextmanager
def windows_job(worker):
    # The supervisor owns the non-inheritable handle, so Windows also cleans
    # up the tree if PowerShell or the OS terminates the supervisor itself.
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_longlong), ("job_time", ctypes.c_longlong),
                    ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
                    ("max_working_set", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("basic", BasicLimits), ("io", ctypes.c_ulonglong * 6),
                    ("memory", ctypes.c_size_t * 4)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    api.CreateJobObjectW.restype = wintypes.HANDLE
    api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    api.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job = api.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not (api.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
                and api.AssignProcessToJobObject(job, int(worker._handle))):
            raise ctypes.WinError(ctypes.get_last_error())
        # The worker waits for this byte before it can touch the queue or
        # create tools. EOF means the supervisor failed to contain the worker.
        worker.stdin.write("\n")
        worker.stdin.close()
        yield lambda: api.TerminateJobObject(job, 1)
    finally:
        if not worker.stdin.closed:
            worker.stdin.close()
        api.CloseHandle(job)


def supervise(command, seconds):
    start = last = time.monotonic()
    deadline = start + seconds
    windows = os.name == "nt"
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP, "stdin": subprocess.PIPE}
               if windows else {"start_new_session": True})
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "GALLERY_CLI_DEADLINE": str(deadline)}
    if windows and command[0] == sys.executable and sys.executable != sys._base_executable:
        # Launch the actual interpreter, retaining its virtual environment.
        # Terminating a Windows venv redirector alone would leave Python alive.
        env["__PYVENV_LAUNCHER__"] = sys.executable
        command = [sys._base_executable, *command[1:]]
    with subprocess.Popen(command, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                          env=env, **options) as worker, (windows_job(worker) if windows else nullcontext()) as stop_tree:
        def forward():
            nonlocal last
            for line in worker.stderr:
                last = time.monotonic()
                notice(line.rstrip("\r\n"))

        reader = threading.Thread(target=forward, daemon=True)
        reader.start()
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    notice("错误：处理时间预算已用尽，正在停止。请查看队列或批次回执后重试。")
                    return 124
                code = worker.poll()
                if code is not None:
                    return code
                now = time.monotonic()
                if now - last >= 7:
                    notice(f"仍在等待当前阶段返回 | 已运行 {now - start:.1f} 秒")
                    last = now
                # On Windows Popen.wait(timeout) can re-enter the native
                # wait with a negative timeout when Ctrl+C races expiry.
                time.sleep(min(.2, remaining))
        except KeyboardInterrupt:
            notice("收到 Ctrl+C，正在中断操作。")
            return 130
        finally:
            try:
                if worker.poll() is None:
                    try:
                        if windows:
                            worker.send_signal(signal.CTRL_BREAK_EVENT)
                        else:
                            os.killpg(worker.pid, signal.SIGINT)
                        grace = time.monotonic() + 2
                        while worker.poll() is None and time.monotonic() < grace:
                            time.sleep(.05)
                    except (OSError, KeyboardInterrupt):
                        pass
            finally:
                if windows:
                    stop_tree()
                    if worker.poll() is None:
                        worker.kill()
                else:
                    try:
                        os.killpg(worker.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                worker.wait()
                reader.join(timeout=2)
