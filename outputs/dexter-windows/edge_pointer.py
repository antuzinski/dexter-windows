"""Virtual pointer for a captured Edge tab. Never injects system input."""
import io
import base64
import time
from io import BytesIO
from threading import Event
from PIL import Image, ImageDraw
from vla_client.config import JPEG_QUALITY
from vla_client.screen import ScreenPoint
from vla_client.session import ThinSession, FixedEndpoint, ENDED_PHASES, EndRule, Phase
from vla_protocol import Platform, Rect


class BackgroundFrames:
    def __init__(self, target, desktop):
        self.target = target
        self.desktop = desktop

    def capture(self, rect, include_cursor=False):
        frame = self.target.image().crop((rect.x, rect.y, rect.x + rect.w, rect.y + rect.h))
        if include_cursor:
            cursor = self.desktop.position()
            x, y = cursor.x - rect.x, cursor.y - rect.y
            ImageDraw.Draw(frame).polygon(
                [(x, y), (x, y + 16), (x + 4, y + 12), (x + 11, y + 12)],
                fill="white", outline="black",
            )
        return frame


    def start(self, display):
        self.target.check()

    def check(self):
        self.target.check()

    def newest(self, rect):
        with io.BytesIO() as data:
            self.capture(rect, include_cursor=True).save(data, format="JPEG", quality=JPEG_QUALITY)
            return data.getvalue()

    def stop(self):
        pass

    def restarts(self):
        return ()


class Mouse:
    def __init__(self, target, box):
        self.reset(target, box)

    def reset(self, target, box):
        self.target = target
        self.box = box
        self.point = ScreenPoint(box.x + box.w // 2, min(box.y + box.h + 20, target.display.h - 1))
        self.down = self.sent = False

    def display_rects(self):
        return (self.target.display,)

    def list_windows(self):
        return ()

    def position(self):
        return self.point

    def apply(self, command):
        self.target.check()
        self.point = command.position
        b = self.box
        if not (b.x <= self.point.x < b.x + b.w and b.y <= self.point.y < b.y + b.h):
            return
        if command.left_down == self.down or self.sent:
            return
        self.down = command.left_down
        if not self.down:
            self.sent = True
            self.click_point = self.point

    def release_all(self):
        self.down = False


class TabDisplay:
    # Warm up on a blank canvas while Edge connects. Only real crops reach play().
    display = visible = Rect(0, 0, 1024, 768)

    def image(self):
        return Image.new("RGB", (self.display.w, self.display.h), "white")

    def check(self):
        pass


class BrowserFrame(TabDisplay):
    def __init__(self, encoded_frame):
        data = base64.b64decode(encoded_frame, validate=True)
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > 4_000_000:
                raise ValueError("Frame exceeds the control crop size limit")
            factor = min(2, 1024 / image.width, 768 / image.height)
            width, height = round(image.width * factor), round(image.height * factor)
            content = image.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        self.frame = Image.new("RGB", (self.display.w, self.display.h), "white")
        self.content = Rect((self.frame.width - width) // 2, (self.frame.height - height) // 2, width, height)
        self.frame.paste(content, (self.content.x, self.content.y))

    def image(self):
        return self.frame

class TargetMiss(RuntimeError):
    """The model did not complete a click inside the measured rectangle."""



class EdgePointer:
    def __init__(self):
        self.session = None
        self.calls = 0
        self.stopped = Event()

    def close(self):
        self.stopped.set()
        if self.session:
            self.session.close()
            self.session = None

    def connect(self, edge=None, box=None, name="edge-tab-dexter"):
        if edge is None:
            edge = TabDisplay()
            box = edge.display
        if self.session is None:
            self.mouse = Mouse(edge, box)
            self.frames = BackgroundFrames(edge, self.mouse)
            self.session = ThinSession(FixedEndpoint("ws://127.0.0.1:8765/ws", None),
                                       self.mouse, self.frames, Platform.LINUX, name)
            self.session.open()
        else:
            if edge.display != self.mouse.target.display:
                raise ValueError("Virtual display changed")
            self.mouse.reset(edge, box)
            self.frames.target = edge

    def open(self, edge, box, name):
        self.connect(edge, box, name)
        deadline = time.monotonic() + 55
        while (state := self.session.state()).phase is not Phase.READY:
            if state.phase in ENDED_PHASES or time.monotonic() > deadline or self.stopped.wait(.1):
                raise RuntimeError(state.shown())
        return state.model

    def play(self, edge, box, view, label, name):
        model = self.open(edge, box, name)
        instruction = (
            f'Click the visible control labeled "{label}".'
            if label
            else 'Click the round dark blue send button with a white arrow pointing right, near the bottom right corner of the text composer.'
        )
        self.calls += 1
        outcome = self.session.play_pointer(instruction, view, 20, self.stopped, EndRule.RELEASE)
        if not self.mouse.sent or self.stopped.is_set():
            raise TargetMiss("Dexter missed the control: " + outcome.how.value)
        return self.mouse.click_point, model

    def predict(self, rect, clip, frame, label):
        x, y, width, height = rect
        clip_x, clip_y, clip_width, clip_height = clip
        if clip_width <= 0 or clip_height <= 0:
            raise ValueError("The clip must have positive dimensions")
        if not (clip_x <= x < x + width <= clip_x + clip_width
                and clip_y <= y < y + height <= clip_y + clip_height):
            raise ValueError("The target is outside the clip")
        edge = BrowserFrame(frame)
        scale_x = edge.content.w / clip_width
        scale_y = edge.content.h / clip_height
        offset_x = edge.content.x - clip_x * scale_x
        offset_y = edge.content.y - clip_y * scale_y
        box = Rect(round(x * scale_x + offset_x), round(y * scale_y + offset_y),
                   round(width * scale_x), round(height * scale_y))
        if not (0 <= box.x < box.x + box.w <= edge.display.w and 0 <= box.y < box.y + box.h <= edge.display.h):
            raise ValueError("Invalid scaled target")
        point, model = self.play(edge, box, edge.display, label, "edge-tab-dexter")
        return {"x": (point.x - offset_x) / scale_x, "y": (point.y - offset_y) / scale_y,
                "model": model, "prediction": self.calls}
