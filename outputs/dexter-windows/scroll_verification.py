import asyncio
import io
import re
import time
from threading import Event, Thread

from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

from PIL import Image
from vla_client.session import EndRule


def normalized_label(text):
    return " ".join(text.casefold().split())


class VisibleLabel:
    def __init__(self, label, screenshot):
        self.label = label
        self.screenshot = screenshot
        self.visible = Event()
        self.closed = Event()
        self.error = None
        self.thread = Thread(target=self.watch, daemon=True)

    def bitmap(self):
        image = self.screenshot()
        limit = OcrEngine.max_image_dimension
        image.thumbnail((limit, limit))
        writer = DataWriter()
        writer.write_bytes(image.convert("RGBA").tobytes())
        return SoftwareBitmap.create_copy_from_buffer(
            writer.detach_buffer(), BitmapPixelFormat.RGBA8, *image.size,
        )

    async def scan(self):
        engine = OcrEngine.try_create_from_language(Language("en-US")) if self.label.isascii() else None
        engine = engine or OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            raise RuntimeError("Install a Windows OCR language to verify scroll targets")
        wanted = re.compile(r"(?<!\w)" + re.escape(normalized_label(self.label)) + r"(?!\w)")
        while not self.closed.is_set():
            bitmap = self.bitmap()
            try:
                result = await engine.recognize_async(bitmap)
            finally:
                bitmap.close()
            if any(wanted.search(normalized_label(line.text)) for line in result.lines):
                self.visible.set()
                return
            await asyncio.sleep(0.35)

    def watch(self):
        try:
            asyncio.run(self.scan())
        except Exception as error:
            self.error = error

    def close(self):
        self.closed.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=3)


def play_until_visible(session, instruction, view, verifier, timeout):
    deadline = time.monotonic() + timeout
    verifier.thread.start()
    try:
        # Give OCR a chance to recognize a row that was visible before the first wheel event.
        verifier.visible.wait(0.6)
        while not verifier.visible.is_set() and verifier.error is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            session.play_pointer(instruction, view, min(remaining, 15), verifier.visible, EndRule.STATUS)
            verifier.visible.wait(min(0.6, max(0, deadline - time.monotonic())))
        if verifier.error is not None:
            raise RuntimeError(f"Could not verify the scroll target: {verifier.error}") from verifier.error
        return verifier.visible.is_set()
    finally:
        verifier.close()
