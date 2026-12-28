"""Private Chrome for Testing. Only Dexterity executes commands or observes the page."""

import atexit
import json
import msvcrt
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import win32con
import win32event
import win32gui
import win32process
import win32service
from versions import DEXTERITY

W = Path(__file__).resolve().parents[2] / "work"
EXT = W / "dexterity-extension"
UP = W / "runtime"


def chrome_path():
    if os.getenv("DEXTERITY_CHROME"):
        return Path(os.environ["DEXTERITY_CHROME"]).resolve(strict=True)
    bundled = W / "chrome-win64/chrome.exe"
    if bundled.is_file():
        return bundled
    root = Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"
    choices = list(root.glob("chromium-*/chrome-win64/chrome.exe"))
    if not choices:
        raise RuntimeError("Set DEXTERITY_CHROME to Chrome for Testing")
    return max(choices, key=lambda p: p.stat().st_mtime)


class Session:
    def __init__(self, url):
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Provide a web URL without credentials")
        self.inbox = queue.Queue()
        self.out = queue.Queue()
        self.lock = open(UP / "profile.lock", "a+b")
        try:
            msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.lock.close()
            raise RuntimeError("Private Dexterity session in use")
        self.handle = self.desk = self.http = None
        self.config = EXT / "local.json"
        try:
            self.launch(url)
        except BaseException:
            self.close()
            raise

    def launch(self, url):
        token = "/" + secrets.token_urlsafe(32) + "/"
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def valid(self):
                return (
                    self.path.startswith(token)
                    and self.headers.get("Host") == self.server.server_name_local
                    and (
                        not self.headers.get("Origin")
                        or re.fullmatch(r"chrome-extension://[a-p]{32}", self.headers["Origin"])
                    )
                )

            def do_GET(self):
                if not self.valid() or self.path[len(token) :] not in (
                    "dexter-tcq3-v2.bin",
                    "t-decision-1-2b-tcq4.bin",
                ):
                    return self.send_error(404)
                p = UP / self.path[len(token) :]
                with p.open("rb") as f:
                    self.send_response(200)
                    self.send_header("Content-Length", str(p.stat().st_size))
                    self.end_headers()
                    shutil.copyfileobj(f, self.wfile, 1024 * 1024)

            def do_POST(self):
                if not self.valid() or self.path not in (token + "next", token + "failed"):
                    return self.send_error(404)
                n = int(self.headers.get("Content-Length", 0))
                if not 0 < n <= 2000000:
                    return self.send_error(400)
                result = json.loads(self.rfile.read(n))
                if result is not None:
                    owner.inbox.put(result)
                try:
                    cmd = owner.out.get(timeout=3)
                except queue.Empty:
                    cmd = {"op": "idle"}
                data = json.dumps(cmd).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.server_name_local = "127.0.0.1:" + str(self.http.server_port)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        name = "Dexterity_" + secrets.token_hex(12)
        self.desk = win32service.CreateDesktop(name, 0, win32con.GENERIC_ALL, None)
        si = win32process.STARTUPINFO()
        si.lpDesktop = "winsta0\\" + name
        si.dwFlags = win32con.STARTF_USESHOWWINDOW
        si.wShowWindow = win32con.SW_SHOWMINNOACTIVE
        CHROME = chrome_path()
        args = [
            str(CHROME),
            "--user-data-dir=" + str(W / "dexterity-chrome"),
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            "--disable-search-engine-choice-screen",
            "--start-minimized",
            "--disable-extensions-except=" + str(EXT),
            "--load-extension=" + str(EXT),
            "--disable-features=CalculateNativeWinOcclusion",
            url,
        ]
        # Initialize an empty profile on the private desktop before passing any target URL.
        # Chrome for Testing can stall before loading extensions on the first launch.
        prefs = W / "dexterity-chrome/Default/Secure Preferences"
        if not prefs.exists():
            init_args = args[:-1] + ["about:blank"]
            child, thread, _, _ = win32process.CreateProcess(
                str(CHROME), subprocess.list2cmdline(init_args), None, None, False, 0, None, str(W), si
            )
            thread.Close()
            try:
                for _ in range(120):
                    if win32event.WaitForSingleObject(child, 250) != win32event.WAIT_TIMEOUT:
                        break
                    if prefs.exists() and prefs.stat().st_size > 0:
                        time.sleep(2)
                        break
                if not prefs.exists():
                    raise RuntimeError("Chrome could not initialize its private profile")
            finally:
                if win32event.WaitForSingleObject(child, 0) == win32event.WAIT_TIMEOUT:
                    win32process.TerminateProcess(child, 1)
                    win32event.WaitForSingleObject(child, 5000)
                child.Close()
        self.config.write_text(
            json.dumps({"host": "http://" + self.http.server_name_local + token}), encoding="utf8"
        )
        self.handle, thread, self.pid, _ = win32process.CreateProcess(
            str(CHROME), subprocess.list2cmdline(args), None, None, False, 0, None, str(W), si
        )
        thread.Close()
        ready = self.receive(85)
        if ready.get("ready") != DEXTERITY:
            raise RuntimeError(str(ready))
        self.check()

    def check(self):
        if win32event.WaitForSingleObject(self.handle, 0) != win32event.WAIT_TIMEOUT:
            raise RuntimeError("Private Chrome exited")
        windows = [
            h
            for h in self.desk.EnumDesktopWindows()
            if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Chrome_WidgetWin_1"
        ]
        if not windows or any(win32gui.GetForegroundWindow() == int(h) for h in windows):
            raise RuntimeError("Private desktop check failed")

    def receive(self, timeout):
        try:
            return self.inbox.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("Dexterity did not confirm. Check outcome before retrying.")

    def command(self, op, **kwargs):
        self.check()
        self.out.put(dict(op=op, **kwargs))
        r = self.receive(90)
        self.check()
        if "error" in r:
            raise RuntimeError(r["error"])
        return r

    def close(self):
        if self.handle:
            self.out.put({"op": "close"})
            if win32event.WaitForSingleObject(self.handle, 6000) == win32event.WAIT_TIMEOUT:
                win32process.TerminateProcess(self.handle, 1)
                win32event.WaitForSingleObject(self.handle, 3000)
            self.handle.Close()
            self.handle = None
        if self.http:
            self.http.shutdown()
            self.http.server_close()
        if self.desk:
            self.desk.CloseDesktop()
        self.config.unlink(missing_ok=True)
        self.lock.close()


active = None
mutex = threading.Lock()


def close():
    global active
    if active:
        prev, active = active, None
        prev.close()


atexit.register(close)


def dexterity_browser(operation: str, url: str = "", instruction: str = "") -> dict:
    """Dexterity only, isolated Chrome. open(url), observe, run(url=exact observed URL, instruction=one Dexterity line), close. Verify after each action. No automatic replay. Never enter secrets."""
    global active
    with mutex:
        if operation == "close":
            close()
            return {"closed": True}
        if operation == "open":
            if active:
                raise ValueError("Close the existing session first")
            active = Session(url)
            operation = "observe"
        if active is None:
            raise ValueError("Open a session first")
        try:
            if operation == "observe":
                return active.command("observe")
            if (
                operation == "run"
                and url
                and instruction.strip()
                and len(instruction) <= 4096
                and "\n" not in instruction
            ):
                return active.command("run", expected=url, line=instruction)
            raise ValueError("Invalid Dexterity command")
        except TimeoutError:
            close()
            raise


if __name__ == "__main__":
    import sys

    try:
        for line in sys.stdin:
            try:
                result = dexterity_browser(**json.loads(line))
            except Exception as error:
                result = {"error": str(error)}
            print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        close()
