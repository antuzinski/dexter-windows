import io

from PIL import ImageDraw
from vla_client.config import JPEG_QUALITY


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
                fill="white",
                outline="black",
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
