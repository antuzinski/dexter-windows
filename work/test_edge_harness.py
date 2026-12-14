"""Queue and relay regression tests. No input is dispatched."""
import json
import base64
import io
from types import SimpleNamespace
from PIL import Image
import sys
import unittest
import time
from unittest.mock import patch
import win32gui as gui
import win32con as wc
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outputs" / "dexter-windows"))
from edge_queue import Step
from edge_harness import Relay, Harness
from player_edge import EdgePlayer
from vla_client.session import SessionState, Phase
from player_windows import WindowsStep, ScopedDesktop, WindowsPlayer
from dexter_base.player import Change
from vla_protocol import Rect
from edge_visibility import CaptureWindow


class TestCaptureWindow(unittest.TestCase):
    def test_no_activation(self):
        # A tiny tool window owned by the test. The user's Edge is never touched.
        foreground = gui.GetForegroundWindow()
        hwnd = gui.CreateWindowEx(wc.WS_EX_TOOLWINDOW, "Static", "Dexter fixture",
                                  wc.WS_POPUP, -20000, -20000, 8, 8, 0, 0, 0, None)
        self.addCleanup(gui.DestroyWindow, hwnd)
        gui.ShowWindow(hwnd, wc.SW_SHOWMINNOACTIVE)
        self.assertTrue(gui.IsIconic(hwnd))
        window = CaptureWindow()
        with patch("edge_visibility.matches_edge", side_effect=lambda h, t: h == hwnd):
            self.assertTrue(window.restore("Dexter fixture", "token"))
            self.assertFalse(gui.IsIconic(hwnd))
            self.assertEqual(gui.GetForegroundWindow(), foreground)
            self.assertFalse(window.release("another"))
            self.assertTrue(window.release("token"))
            self.assertTrue(gui.IsIconic(hwnd))
            self.assertEqual(gui.GetForegroundWindow(), foreground)
            self.assertTrue(window.restore("Dexter fixture", "again"))
            with patch("edge_visibility.time.monotonic", return_value=float("inf")):
                window.expire()
            self.assertTrue(gui.IsIconic(hwnd))
            self.assertEqual(gui.GetForegroundWindow(), foreground)


class TestQueue(unittest.TestCase):
    def setUp(self):
        session = SimpleNamespace(state=lambda:SessionState(Phase.READY),
                                  capture_restarts=lambda:[],keepalive=lambda:None)
        self.q = EdgePlayer(SimpleNamespace(session=session,mouse=None),lambda req,p:dict(x=12,y=12))
        self.addCleanup(self.q.shutdown)
        self.a = Step(id="a", action="type", text="test")
        self.b = Step(id="b", action="pointer", label="Отправить", text="test")
        self.q.update([self.a, self.b], [], False)

    def claim(self):
        return self.q.request({"op": "next"})["lease"]

    def test_edit_remove_and_hold(self):
        self.q.request(dict(op="fail", lease=self.claim()))
        self.assertIn("held", self.q.request({"op": "next"}))
        self.q.update([Step(id="a", action="type", text="retry")], ["b"], False)
        self.assertEqual(self.q.status()["pending"], ["a"])
        self.assertEqual(self.q.request({"op": "next"})["step"]["text"], "retry")

    def test_single_consumer_and_replay(self):
        lease = self.claim()
        self.assertNotIn("step", self.q.request({"op":"next"}))
        self.q.request(dict(op="commit", lease=lease))
        with self.assertRaises(ValueError):
            self.q.request(dict(op="commit", lease=lease))
        self.q.request(dict(op="done", lease=lease))
        with self.assertRaises(ValueError):
            self.q.update([self.a], [], False)

    def test_stop_revokes_lease(self):
        lease = self.claim()
        self.q.update([], [], True)
        with self.assertRaises(ValueError):
            self.q.request(dict(op="commit", lease=lease))
        self.assertFalse(self.q.status()["pending"])

    def pointer(self):
        lease = self.claim()
        self.q.request(dict(op="commit", lease=lease))
        self.q.request(dict(op="done", lease=lease))
        lease = self.claim()
        with self.assertRaises(ValueError):
            self.q.request(dict(op="commit", lease=lease))
        out = io.BytesIO()
        Image.new("RGB",(48,48),"blue").save(out,"JPEG")
        frame = dict(label="Отправить",rect=[4,4,16,16],clip=[0,0,48,48],
                     data=base64.b64encode(out.getvalue()).decode())
        with self.assertRaises(ValueError):
            self.q.frame_request(dict(frame,lease="stale"))
        self.q.frame_request(dict(frame,lease=lease))
        return lease

    def test_uncertain_click_requires_reconciliation(self):
        lease = self.pointer()
        self.q.request(dict(op="commit", lease=lease))
        self.q.request(dict(op="fail", lease=lease))
        with self.assertRaises(ValueError):
            self.q.update([self.b], [], False)
        self.assertEqual(self.q.status()["held"]["reason"], "verify_before_retry")
        self.assertNotIn("step", self.q.request({"op":"next"}))
        self.q.update([], ["b"], False)
        self.assertFalse(self.q.status()["pending"])

    def test_on_error(self):
        h=Harness()
        h.server=SimpleNamespace(queue=self.q)
        lease=self.pointer()
        self.assertIsNone(h.report()[1])
        self.q.request(dict(op="fail",lease=lease,reason="miss"))
        status, preview=h.report()
        self.assertEqual(status,dict(status="held",id="b",reason="miss"))
        self.assertEqual(Image.open(io.BytesIO(preview)).size,(16,16))
        self.q.update([],["b"],False)
        self.assertIsNone(h.report()[1])

    def test_committed_stop(self):
        lease=self.pointer()
        self.q.request(dict(op="commit",lease=lease))
        self.q.update([],[],True)
        self.q.update([],[],True)
        self.assertEqual(self.q.status()["pending"],["b"])
        self.assertEqual(self.q.status()["held"]["reason"],"verify_before_retry")
        with self.assertRaises(ValueError):
            self.q.enqueue_chat("retry","test",False)
        self.q.update([],["b"],False)

    def test_windows_adapter_no_input(self):
        rect=Rect(0,0,120,120)
        target=SimpleNamespace(visible=rect,check=lambda:None)
        desktop=ScopedDesktop(target)
        self.assertEqual(desktop.display_rects(),(rect,))
        with self.assertRaisesRegex(RuntimeError,'Outside target'):
            desktop.apply(SimpleNamespace(position=SimpleNamespace(x=130,y=0)))
        self.q.session.desktop=desktop
        player=WindowsPlayer(self.q.session,desktop,desktop,lambda s:None,.25)
        self.addCleanup(player.shutdown)
        task=WindowsStep(id='w',action='wait',seconds=.01).build(rect)
        player.steer(Change((task,)))
        with player.cond:
            self.assertTrue(player.cond.wait_for(lambda:bool(player.ended),2))
            self.assertIsNone(player.held)
        player.request_stop()
        with self.assertRaisesRegex(RuntimeError,'Input stopped'):
            desktop.check_input()
        self.assertEqual(WindowsStep(id='p',action='pointer',instruction='click').build(rect).action.view,rect)

    def test_invalid_batch(self):
        with self.assertRaises(ValueError):
            self.q.update([self.b, self.b], ["a"], False)
        self.assertEqual(self.q.status()["pending"], ["a", "b"])
        with self.assertRaises(ValueError):
            Step(id="x", action="key", key="Enter")
        with self.assertRaises(ValueError):
            Step(id="x", action="pointer", label="Отправить")

    def test_standalone(self):
        relay = Relay(standalone=True)
        relay.thread.start()
        self.addCleanup(relay.finish)
        deadline = time.monotonic() + 55
        while relay.pointer.session.state().phase.value in ("opening", "reconnecting") and time.monotonic() < deadline:
            time.sleep(.1)
        self.assertEqual(relay.pointer.session.state().phase.value, "ready")
        def request(data, origin="http://" + relay.host):
            req = Request(relay.url, data=json.dumps(data).encode(), headers={
                "Content-Type":"application/json", "Origin":origin})
            with urlopen(req, timeout=5) as reply:
                return json.load(reply)
        with self.assertRaises(HTTPError) as error:
            request({"op":"next"}, "https://giga.chat")
        self.assertEqual(error.exception.code, 403)
        with self.assertRaises(HTTPError):
            request({"op":"restore_for_capture","title":"Edge","lease":"invalid"})
        self.assertEqual(request({"op":"act","actions":[self.a.model_dump()]})["pending"], ["a"])
        lease = request({"op":"next"})["lease"]
        with self.assertRaises(HTTPError):
            request({"op":"restore_for_capture","title":"Edge","lease":lease})
        self.assertTrue(request({"op":"commit","lease":lease})["ok"])
        self.assertEqual(request({"op":"done","lease":lease})["done"], {"a":"type"})
        self.assertEqual(request({"op":"report","image":True}), {"status":"idle","steps":1})
        request({"op":"chat","id":"message","text":"test","locate_only":True})
        token = request({"op":"next"})["lease"]
        request(dict(op="fail",reason="duplicate",lease=token))
        self.assertEqual(request({"op":"report","image":True}),
                         {"status":"held","id":"message-type","reason":"duplicate"})
        self.assertTrue(request({"stop":True})["stopped"])


if __name__ == "__main__":
    unittest.main()
