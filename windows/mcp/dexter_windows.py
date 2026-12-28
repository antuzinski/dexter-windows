import sys
from pathlib import Path

from versions import DEXTER, ROOT, WORK

sdk = Path(__file__).resolve().parents[2] / "work/runtime/lib"
sys.path.insert(0, str(sdk))
import vla_client

if sdk not in Path(vla_client.__file__).resolve().parents:
    raise RuntimeError("Missing Dexter runtime. Run setup first.")
import win32api
import win32gui
import win32process
from dexterity_local import dexterity_browser


def require_native(hwnd):
    if win32gui.GetClassName(hwnd) == "#32770":
        return  # Native Windows file dialogs, including browser-owned dialogs
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    handle = win32api.OpenProcess(0x1000, False, pid)
    try:
        name = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_ulong(len(name))
        if not ctypes.windll.kernel32.QueryFullProcessImageNameW(
            ctypes.c_void_p(int(handle)), 0, name, ctypes.byref(size)
        ):
            raise RuntimeError("Cannot verify target process")
        exe = Path(name.value).name.lower()
    finally:
        handle.Close()
    if exe in {
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "brave.exe",
        "opera.exe",
        "vivaldi.exe",
        "browser.exe",
        "iexplore.exe",
        "waterfox.exe",
        "chromium.exe",
        "arc.exe",
        "zen.exe",
        "librewolf.exe",
        "tor.exe",
    } or win32gui.GetClassName(hwnd) in ("MozillaWindowClass", "IEFrame"):
        raise RuntimeError("Browser target blocked. Use dexterity_browser only.")


import ctypes
import io
import os
import subprocess
import time
from ctypes import wintypes
from threading import Event, Lock
from urllib.parse import urlsplit

import mss
from background_window import BackgroundTarget
from mcp.server.fastmcp import FastMCP
from native_frames import BackgroundFrames
from PIL import Image, ImageDraw
from player_windows import WindowsStep, play_batch
from scroll_verification import VisibleLabel, play_until_visible
from vla_client.config import JPEG_QUALITY
from vla_client.screen import ScreenPoint
from vla_client.session import ENDED_PHASES, EndRule, FixedEndpoint, Phase, ThinSession
from vla_protocol import Platform, Rect

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = (wintypes.POINT,)
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("data", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("mouse", MouseInput)]


def send_mouse(flags, data=0):
    event = Input(0, MouseInput(0, 0, data, flags, 0, 0))
    if user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
        raise OSError("Windows rejected mouse input; check desktop access and app elevation")


def title_of(hwnd):
    title = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title, len(title))
    return title.value


def bounds_of(hwnd):
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    return Rect(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def overlaps(a, b):
    left, top = max(a.x, b.x), max(a.y, b.y)
    right, bottom = min(a.x + a.w, b.x + b.w), min(a.y + a.h, b.y + b.h)
    return Rect(left, top, max(0, right - left), max(0, bottom - top))


class Target:
    def __init__(self, expected_title):
        title_substring = expected_title.strip().casefold()
        if not title_substring:
            raise ValueError("Provide the target window title")
        deadline = time.monotonic() + 8
        while True:
            self.hwnd = user32.GetForegroundWindow()
            self.title = title_of(self.hwnd)
            if self.hwnd and title_substring in self.title.casefold():
                break
            if time.monotonic() >= deadline:
                raise ValueError(f'Target must be foreground. Current window: "{self.title}"')
            time.sleep(0.1)
        require_native(self.hwnd)
        self.bounds = bounds_of(self.hwnd)
        with mss.MSS() as capture:
            monitors = [Rect(m["left"], m["top"], m["width"], m["height"]) for m in capture.monitors[1:]]
        self.display = max(monitors, key=lambda m: overlaps(m, self.bounds).w * overlaps(m, self.bounds).h)
        self.visible = overlaps(self.display, self.bounds)
        if not self.visible.w or not self.visible.h:
            raise RuntimeError("The target has no visible area")

    def check(self):
        require_native(self.hwnd)
        if user32.GetForegroundWindow() != self.hwnd or bounds_of(self.hwnd) != self.bounds:
            raise RuntimeError("Target lost focus or moved during the action")


def cursor_position():
    point = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        raise ctypes.WinError(ctypes.get_last_error())
    return ScreenPoint(point.x, point.y)


class Frames:
    def __init__(self, target):
        self.target = target

    def start(self, display):
        self.check()

    def check(self):
        self.target.check()

    def capture(self, rect, include_cursor=False):
        self.check()
        area = overlaps(rect, self.target.visible)
        frame = Image.new("RGB", (rect.w, rect.h))
        if area.w and area.h:
            with mss.MSS() as capture:
                screenshot = capture.grab({"left": area.x, "top": area.y, "width": area.w, "height": area.h})
            self.check()
            x, y = area.x - rect.x, area.y - rect.y
            frame.paste(Image.frombytes("RGB", (area.w, area.h), screenshot.bgra, "raw", "BGRX"), (x, y))
            cursor = cursor_position()
            if (
                include_cursor
                and area.x <= cursor.x < area.x + area.w
                and area.y <= cursor.y < area.y + area.h
            ):
                arrow = ((0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (12, 12))
                ImageDraw.Draw(frame).polygon(
                    [(cursor.x - rect.x + dx, cursor.y - rect.y + dy) for dx, dy in arrow],
                    fill="white",
                    outline="black",
                )
        return frame

    def newest(self, rect):
        with io.BytesIO() as data:
            self.capture(rect, include_cursor=True).save(data, format="JPEG", quality=JPEG_QUALITY)
            return data.getvalue()

    def stop(self):
        pass

    def restarts(self):
        return ()


class Desktop:
    def __init__(self, target, action, direction):
        self.target = target
        self.action = action
        self.wheel_sign = -1 if direction == "down" else 1
        self.left = False
        self.clicks = 0
        self.scroll_ticks = 0
        self.lock = Lock()

    def display_rects(self):
        return (self.target.display,)

    def list_windows(self):
        return ()

    def position(self):
        return cursor_position()

    def apply(self, command):
        with self.lock:
            self.target.check()
            if self.action == "click" and self.clicks:
                return
            x, y = command.position.x, command.position.y
            rect = self.target.visible
            if not (rect.x <= x < rect.x + rect.w and rect.y <= y < rect.y + rect.h):
                if self.left and not command.left_down:
                    send_mouse(4)
                    self.left = False
                return
            point = wintypes.POINT(x, y)
            hit = user32.GetAncestor(user32.WindowFromPoint(point), 2)
            if hit != self.target.hwnd:
                if command.left_down or command.scroll_ticks or self.left:
                    raise RuntimeError("Dexter aimed at an obstructed point")
                return
            if not user32.SetCursorPos(x, y):
                raise ctypes.WinError(ctypes.get_last_error())
            self.target.check()
            if self.action == "click" and command.left_down != self.left:
                send_mouse(2 if command.left_down else 4)
                self.left = command.left_down
                if not self.left:
                    self.clicks += 1
            if self.action == "scroll" and command.scroll_ticks * self.wheel_sign > 0:
                send_mouse(0x800, 120 * command.scroll_ticks)
                self.scroll_ticks += abs(command.scroll_ticks)

    def release_all(self):
        with self.lock:
            if self.left:
                send_mouse(4)
                self.left = False


class BackgroundDesktop(Desktop):
    def __init__(self, target, direction):
        super().__init__(target, "scroll", direction)
        self.cursor = ScreenPoint(target.visible.w // 2, target.visible.h // 2)

    def position(self):
        return self.cursor

    def apply(self, command):
        self.cursor = command.position
        if command.scroll_ticks * self.wheel_sign > 0 and self.target.scroll(
            self.cursor, command.scroll_ticks
        ):
            self.scroll_ticks += 1


service = FastMCP(
    "Dexter Windows and Dexterity",
    instructions=(
        "Use dexterity_browser exclusively for web UI in isolated Chrome. No fallback. "
        "Dexter is only for native Windows apps and dialogs. Warn before real input."
    ),
)
service.tool()(dexterity_browser)
transaction = Lock()


@service.tool()
def dexter_prepare() -> dict:
    """Check or start the local Windows model without UI input. Poll until ready before desktop work."""
    script = Path(__file__).with_name("start-dexter.ps1")
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script)],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=40,
    )
    status = proc.stdout.decode(errors="replace").strip()
    if proc.returncode or status not in ("ready", "starting"):
        raise RuntimeError(proc.stderr.decode(errors="replace")[-600:] or "Unexpected launcher response")
    result = {"version": DEXTER, "status": status}
    updates = WORK / "updates"
    if (updates / "error.json").exists():
        result["update_check"] = "See work/updates/error.json"
    try:
        import json

        report = json.loads((updates / "status.json").read_text(encoding="utf8"))
        if "archive" in report:
            result["update_available"] = report["latest"]
            result["archive"] = report["archive"]
    except (OSError, ValueError, KeyError):
        pass
    return result


def perform(action, window_title, instruction, timeout, direction=None, label=None, background=False):
    with transaction:
        if background:
            target = BackgroundTarget(window_title)
            require_native(target.hwnd)
            desktop = BackgroundDesktop(target, direction)
            frames = BackgroundFrames(target, desktop)
        else:
            target = Target(window_title)
            desktop = Desktop(target, action, direction)
            frames = Frames(target)
        url = os.environ.get("DEXTER_SERVER_URL", "ws://127.0.0.1:8765/ws")
        endpoint = urlsplit(url)
        if endpoint.scheme != "wss" and endpoint.hostname not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("Remote Dexter endpoints must use wss://")
        session = ThinSession(
            FixedEndpoint(url, os.getenv("DEXTER_API_KEY")), desktop, frames, Platform.WINDOWS, DEXTER
        )
        try:
            session.open()
            deadline = time.monotonic() + 55
            while (state := session.state()).phase is not Phase.READY:
                if state.phase in ENDED_PHASES or time.monotonic() >= deadline:
                    raise RuntimeError(f"Dexter endpoint {endpoint.hostname}: {state.shown()}")
                time.sleep(0.15)
            if label is None:
                result = session.play_pointer(instruction, target.visible, timeout, Event(), EndRule.RELEASE)
                outcome = {"model_result": result.how.value}
            else:
                verifier = VisibleLabel(label, lambda: frames.capture(target.visible))
                reached = play_until_visible(session, instruction, target.visible, verifier, timeout)
                outcome = {
                    "status": "target_visible" if reached else "target_not_verified",
                    "target": label,
                    "target_visible": reached,
                }
            return {
                "window": target.title,
                "model": state.model,
                **outcome,
                "input_sent": bool(desktop.clicks or desktop.scroll_ticks),
                "clicks_sent": desktop.clicks,
                **(
                    {"page_scrolls_sent": desktop.scroll_ticks}
                    if background
                    else {"wheel_ticks_sent": desktop.scroll_ticks}
                ),
            }
        finally:
            session.close()


@service.tool()
def dexter_click(window_title: str, target_label: str) -> dict:
    """Ask Dexter to left-click the visible label in a matching foreground window."""
    if not target_label.strip():
        raise ValueError("Specify a visible target label")
    return perform("click", window_title, f'Click "{target_label}".', 16)


@service.tool()
def dexter_scroll(window_title: str, direction: str, until_visible: str, background: bool = False) -> dict:
    """Scroll until OCR sees the label. Background mode supports visible, restored windows with a classic scrollbar."""
    if direction not in ("up", "down") or not until_visible.strip():
        raise ValueError("Provide up or down and a target label")
    return perform(
        "scroll",
        window_title,
        f'Scroll {direction} until "{until_visible}" is visible.',
        45,
        direction,
        until_visible,
        background,
    )


@service.tool()
def dexter_desktop(window_title: str, actions: list[WindowsStep], timeout_s: float = 75) -> dict[str, object]:
    """Run an authorized foreground Windows batch with real input. Never use for background jobs.

    Pointer uses an instruction, type uses text, key uses keys, wait uses seconds.
    Verify the outcome before sending dependent input. A failure may follow a partial action.
    """
    with transaction:
        return play_batch(Target(window_title), actions, timeout_s)


if __name__ == "__main__":
    if os.getenv("DEXTER_NO_UPDATES") != "1" and not (WORK / "updates.disabled").exists():
        try:
            subprocess.Popen(
                [sys.executable, str(ROOT / "scripts/updates.py"), "--daily", "--stage"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            pass
    service.run()
