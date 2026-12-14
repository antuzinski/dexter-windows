"""Temporarily restore one minimized Edge window after a tab capture failure."""
import ntpath
import time

import win32api
import win32con as wc
import win32gui as gui
import win32process as process


def matches_edge(hwnd, title):
    if not gui.IsWindowVisible(hwnd) or gui.GetClassName(hwnd) != "Chrome_WidgetWin_1":
        return False
    caption = gui.GetWindowText(hwnd)
    if caption != title and not caption.startswith(title + " - "):
        return False
    pid = process.GetWindowThreadProcessId(hwnd)[1]
    handle = win32api.OpenProcess(0x1000, False, pid)
    try:
        return ntpath.basename(process.GetModuleFileNameEx(handle, 0)).lower() == "msedge.exe"
    finally:
        handle.Close()


def behind(hwnd):
    flags = wc.SWP_NOSIZE | wc.SWP_NOMOVE | wc.SWP_NOACTIVATE | wc.SWP_NOOWNERZORDER
    gui.SetWindowPos(hwnd, wc.HWND_BOTTOM, 0, 0, 0, 0, flags)


class CaptureWindow:
    def __init__(self):
        self.active = None

    def restore(self, title, lease):
        if self.active or not isinstance(title, str) or not title.strip():
            return False
        candidates = []

        def collect(hwnd, _):
            try:
                if matches_edge(hwnd, title):
                    candidates.append(hwnd)
            except win32api.error:
                pass

        gui.EnumWindows(collect, None)
        if len(candidates) != 1:
            return False
        hwnd = candidates[0]
        if not gui.IsIconic(hwnd) or gui.GetWindowLong(hwnd, wc.GWL_EXSTYLE) & wc.WS_EX_TOPMOST:
            return False
        foreground = gui.GetForegroundWindow()
        if not foreground or foreground == hwnd or not matches_edge(hwnd, title):
            return False
        identity = process.GetWindowThreadProcessId(hwnd)
        behind(hwnd)
        if not gui.IsIconic(hwnd) or gui.GetForegroundWindow() != foreground:
            return False
        gui.ShowWindow(hwnd, wc.SW_SHOWNOACTIVATE)
        if gui.IsIconic(hwnd) or gui.GetForegroundWindow() == hwnd:
            return False
        self.active = (lease, hwnd, identity, gui.GetWindowRect(hwnd), title, time.monotonic() + 15)
        ready = False
        try:
            behind(hwnd)
            ready = gui.GetForegroundWindow() == foreground and matches_edge(hwnd, title)
            return ready
        finally:
            if not ready:
                self.release()

    def release(self, lease=None):
        if not self.active or (lease is not None and lease != self.active[0]):
            return False
        _, hwnd, identity, bounds, title, _ = self.active
        self.active = None
        try:
            if (gui.IsWindow(hwnd) and process.GetWindowThreadProcessId(hwnd) == identity
                    and not gui.IsIconic(hwnd) and gui.GetWindowRect(hwnd) == bounds
                    and matches_edge(hwnd, title) and gui.GetForegroundWindow() != hwnd):
                gui.ShowWindow(hwnd, wc.SW_SHOWMINNOACTIVE)
                return bool(gui.IsIconic(hwnd))
        except win32api.error:
            pass
        return False

    def expire(self):
        if self.active and time.monotonic() >= self.active[-1]:
            self.release()
