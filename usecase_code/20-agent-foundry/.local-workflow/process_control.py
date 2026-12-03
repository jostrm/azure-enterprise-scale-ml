"""Owned Windows process lifecycle, using an OS handle rather than kill-by-name/PID."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request


class ProcessIdentity:
    def __init__(self, pid):
        if os.name != "nt":
            raise RuntimeError("Managed Start/Stop currently requires Windows; offline actions are portable.")
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.api.OpenProcess.restype = wintypes.HANDLE
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        self.api.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        self.api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.api.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.handle = self.api.OpenProcess(0x1000 | 0x100000 | 0x0001, False, pid)
        if not self.handle:
            if ctypes.get_last_error() == 87:
                raise ProcessLookupError(pid)
            raise OSError("Cannot verify process identity; nothing was stopped.")
        try:
            if not self.alive():
                raise ProcessLookupError(pid)
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
            if not self.api.GetProcessTimes(self.handle, ctypes.byref(created), ctypes.byref(exited),
                                           ctypes.byref(kernel), ctypes.byref(user)):
                raise OSError("Cannot read process creation time.")
            self.start_time = str((created.dwHighDateTime << 32) | created.dwLowDateTime)
            path, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            if not self.api.QueryFullProcessImageNameW(self.handle, 0, path, ctypes.byref(size)):
                raise OSError("Cannot verify executable.")
            self.executable = path.value
        except BaseException:
            self.close()
            raise

    def alive(self):
        return self.api.WaitForSingleObject(self.handle, 0) == 0x102

    def terminate(self):
        if self.alive():
            if not self.api.TerminateProcess(self.handle, 0):
                raise OSError("Cannot stop owned process.")
            if self.api.WaitForSingleObject(self.handle, 5000) != 0:
                raise RuntimeError("Owned process did not exit within five seconds.")

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


def same_path(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def python_command(command, env):
    """Avoid Windows venv redirector children while retaining the selected venv."""
    if os.name != "nt":
        return command, env
    result = subprocess.run(
        [command[0], "-I", "-B", "-c",
         "import json,sys; print(json.dumps([sys.executable,sys._base_executable,sys.prefix]))"],
        env=env, capture_output=True, text=True, check=True, timeout=30)
    executable, base, prefix = json.loads(result.stdout)
    if not same_path(executable, command[0]) or not Path(base).is_file():
        raise RuntimeError("Cannot verify the selected Python executable; no server started.")
    if same_path(base, executable):
        return command, env
    if not same_path(prefix, Path(executable).parent.parent):
        raise RuntimeError("Cannot verify the selected virtual environment; no server started.")
    return [base, *command[1:]], {**env, "__PYVENV_LAUNCHER__": executable}


def load_record(path, root):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if not same_path(record["root"], root):
            raise RuntimeError("Process record root mismatch; refusing to stop anything.")
        if record["version"] != 1 or type(record["pid"]) is not int or record["pid"] <= 0:
            raise ValueError("Invalid process record")
        for key in ("start_time", "executable", "port", "command"):
            if key not in record:
                raise ValueError("Incomplete process record")
        return record
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Invalid process identity record; inspect manually. Nothing was stopped.") from exc


def verified_process(record):
    try:
        process = ProcessIdentity(record["pid"])
    except ProcessLookupError:
        return None
    if process.start_time != record["start_time"] or not same_path(process.executable, record["executable"]):
        process.close()
        raise RuntimeError("Process identity mismatch (possibly reused PID); nothing was stopped.")
    return process


@contextmanager
def control_lock(runtime):
    runtime.mkdir(exist_ok=True)
    ignore = runtime / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    lock = runtime / "control.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError("Another Start/Stop owns control.lock; inspect before removing a stale lock.") from exc
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def healthy(port, path):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(f"http://127.0.0.1:{port}{path}", timeout=0.5) as response:
            return response.status == 200
    except OSError:
        return False


def start(root, command, cwd, env, port, health, timeout=30):
    if os.name != "nt":
        raise RuntimeError("Managed Start requires Windows.")
    root = Path(root).resolve()
    runtime = root / ".quickstart-runtime"
    with control_lock(runtime):
        record_path = runtime / "process.json"
        if record_path.exists():
            record = load_record(record_path, root)
            identity = verified_process(record)
            if identity is not None:
                try:
                    if record["command"] != command or record["port"] != port:
                        raise RuntimeError("Owned instance uses another configuration/port. Stop it explicitly first.")
                    if not healthy(port, health) or not identity.alive():
                        raise RuntimeError("Owned instance is not ready; Stop it and inspect local logs.")
                    print(f"Already ready: http://127.0.0.1:{port} (PID {record['pid']})")
                    return
                finally:
                    identity.close()
            record_path.unlink()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError("Port is occupied. No unrelated process will be stopped or reused.") from exc
        child = identity = None
        try:
            with (runtime / "stdout.log").open("ab") as out, (runtime / "stderr.log").open("ab") as err:
                child = subprocess.Popen(
                    command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
            identity = ProcessIdentity(child.pid)
            record = dict(version=1, pid=child.pid, root=str(root), start_time=identity.start_time,
                          executable=identity.executable, port=port, command=command)
            staging = runtime / "process.json.new"
            staging.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            staging.replace(record_path)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if child.poll() is not None or not identity.alive():
                    raise RuntimeError("Server exited during startup; inspect .quickstart-runtime/stderr.log.")
                if healthy(port, health):
                    time.sleep(0.15)
                    if child.poll() is None and identity.alive():
                        print(f"Ready: http://127.0.0.1:{port} (PID {child.pid}); cloud grounding is NOT verified.")
                        return
                time.sleep(0.15)
            raise RuntimeError("Readiness timed out; inspect .quickstart-runtime/stderr.log.")
        except BaseException:
            if identity is not None:
                identity.terminate()
            elif child is not None and child.poll() is None:
                child.terminate()  # Popen retains this Windows child's handle.
                child.wait(timeout=5)
            record_path.unlink(missing_ok=True)
            (runtime / "process.json.new").unlink(missing_ok=True)
            raise
        finally:
            if identity is not None:
                identity.close()


def stop(root):
    runtime = Path(root) / ".quickstart-runtime"
    if not (runtime / "process.json").is_file():
        print("No managed instance; nothing stopped.")
        return
    with control_lock(runtime):
        path = runtime / "process.json"
        record = load_record(path, root)
        identity = verified_process(record)
        if identity:
            try:
                identity.terminate()
            finally:
                identity.close()
        path.unlink()
        print("Owned instance stopped (or already exited).")
