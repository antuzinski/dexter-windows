from threading import Event
from unittest.mock import MagicMock, patch

import dexter_windows as dw
import player_windows as p
from dexter_win import WinDesktop
from vla_protocol import Rect

target = MagicMock()
target.visible = Rect(0, 0, 1024, 768)
with (
    patch.object(WinDesktop, "type_text") as type_text,
    patch.object(WinDesktop, "press_keys") as press_keys,
    patch.object(p, "WinUserMouse") as watch,
    patch.object(p, "CheckedFrames") as frames,
):
    from io import BytesIO

    from PIL import Image

    def jpeg(r):
        buf = BytesIO()
        Image.new("RGB", (r.w, r.h), "white").save(buf, "JPEG")
        return buf.getvalue()

    frames.return_value.newest.side_effect = jpeg
    frames.return_value.restarts.return_value = ()
    watch.return_value.hook = True
    actions = [
        p.WindowsStep(id="1", action="type", text="Ab"),
        p.WindowsStep(id="2", action="key", keys=["enter"]),
        p.WindowsStep(id="3", action="wait", seconds=0.1),
    ]
    result = p.play_batch(target, actions, 15)
    print(result, type_text.call_count, press_keys.call_count)
    assert result["status"] == "executed" and type_text.call_count == 2 and press_keys.call_count == 1
    stop = Event()
    stop.set()
    try:
        p.ScopedDesktop(target).type_text("Z", stop)
    except RuntimeError:
        pass
    else:
        raise AssertionError()
    assert type_text.call_count == 2
with (
    patch.object(dw.win32gui, "GetClassName", return_value="MozillaWindowClass"),
    patch.object(dw.win32process, "GetWindowThreadProcessId", return_value=(0, __import__("os").getpid())),
):
    try:
        dw.require_native(1)
    except RuntimeError as err:
        assert "Browser target blocked" in str(err)
    else:
        raise AssertionError()
print("desktop batch, cancellation and browser block PASS")
