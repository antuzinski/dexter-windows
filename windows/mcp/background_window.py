import ctypes
from ctypes import wintypes

import win32gui as gui
import win32ui
from PIL import Image
from vla_protocol import Rect

print_window = ctypes.WinDLL("user32", use_last_error=True).PrintWindow
print_window.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)


def matching_windows(title):
    matches = []

    def collect(hwnd, _):
        if gui.IsWindowVisible(hwnd) and title in gui.GetWindowText(hwnd).casefold():
            matches.append(hwnd)

    gui.EnumWindows(collect, None)
    return matches


class BackgroundTarget:
    def __init__(self, title):
        matches = matching_windows(title.strip().casefold()) if title.strip() else []
        if len(matches) != 1:
            raise RuntimeError("Background scrolling needs a unique window title")
        self.hwnd = matches[0]
        self.title = gui.GetWindowText(self.hwnd)
        self.bounds = gui.GetWindowRect(self.hwnd)
        x, y, right, bottom = self.bounds
        self.visible = self.display = Rect(0, 0, right - x, bottom - y)
        self.check()
        self.scrollbars = []
        gui.EnumChildWindows(self.hwnd, self.collect_scrollbar, None)
        if not self.scrollbars:
            raise RuntimeError("This window has no classic Windows scrollbar for background scrolling")

    def check(self):
        if (
            not gui.IsWindow(self.hwnd)
            or gui.IsIconic(self.hwnd)
            or self.bounds != gui.GetWindowRect(self.hwnd)
        ):
            raise RuntimeError("Background capture requires a restored window that stays in place")

    def collect_scrollbar(self, hwnd, _):
        if (
            gui.IsWindowVisible(hwnd)
            and gui.GetClassName(hwnd).casefold() == "scrollbar"
            and gui.GetWindowLong(hwnd, -16) & 1
        ):
            self.scrollbars.append(hwnd)

    def image(self):
        self.check()
        source_handle = gui.GetWindowDC(self.hwnd)
        source = win32ui.CreateDCFromHandle(source_handle)
        dest = source.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        try:
            bitmap.CreateCompatibleBitmap(source, self.visible.w, self.visible.h)
            dest.SelectObject(bitmap)
            if not print_window(self.hwnd, dest.GetSafeHdc(), 2):
                raise RuntimeError("This window could not render for background capture")
            return Image.frombytes(
                "RGB", (self.visible.w, self.visible.h), bitmap.GetBitmapBits(True), "raw", "BGRX"
            )
        finally:
            dest.DeleteDC()
            if bitmap.GetHandle():
                gui.DeleteObject(bitmap.GetHandle())
            gui.ReleaseDC(self.hwnd, source_handle)

    def scroll(self, point, direction):
        self.check()
        active = [bar for bar in self.scrollbars if gui.IsWindow(bar)]
        x, y = self.bounds[:2]
        candidates = []
        for bar in active:
            left, top, right, bottom = gui.GetWindowRect(gui.GetParent(bar))
            if left <= x + point.x < right and top <= y + point.y < bottom:
                candidates.append(bar)
        if len(candidates) != 1:
            candidates = active
        if len(candidates) != 1:
            return False
        bar = candidates[0]
        # WM_VSCROLL, SB_PAGEUP/SB_PAGEDOWN. Deliver to the scrollbar's owner without activating it.
        gui.SendMessageTimeout(gui.GetParent(bar), 0x0115, 3 if direction < 0 else 2, bar, 2, 1000)
        return True
