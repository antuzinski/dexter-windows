"""Adapt PR #3's Player to a tab. No Windows input, window inventory or screen capture."""
import base64
import io
import secrets
import time
from concurrent.futures import Future
from dataclasses import dataclass
from typing import ClassVar

from PIL import Image
from dexter_base.player import Action, Change, Player, Step as Task
from edge_pointer import TargetMiss
from edge_queue import Step, chat_steps
from vla_client.session import ENDED_PHASES, Phase


@dataclass(frozen=True)
class TabAction(Action):
    spec: Step
    tool: ClassVar[str] = "tab"

    def shown(self):
        return self.spec.action  # Keep drafts out of Player event logs.


def button_image(data):
    """Only keep the button itself. Never store a screen, login page or message."""
    if data["label"] != "Отправить":
        return None
    x, y, w, h = data["rect"]
    left, top, cw, ch = data["clip"]
    if not (0 < w <= 96 and 0 < h <= 96 and 0 < cw <= 192 and 0 < ch <= 192):
        return None
    with Image.open(io.BytesIO(base64.b64decode(data["data"], validate=True))) as im:
        if im.width > 512 or im.height > 512:
            return None
        sx, sy = im.width / cw, im.height / ch
        tile = im.crop((int((x-left)*sx), int((y-top)*sy),
                        int((x+w-left)*sx), int((y+h-top)*sy)))
        out = io.BytesIO()
        tile.thumbnail((96, 96))
        tile.convert("RGB").save(out, "JPEG", quality=76)
        return out.getvalue()


class EdgePlayer(Player):
    """Player owns the ordered batch. The browser only leases the current action."""
    def __init__(self, pointer, predict):
        self.pointer, self.predict = pointer, predict
        self.done = {}
        self.lease = self.outcome = self.frame_job = self.preview = None
        self.committed = self.issued = False
        self.failure = None
        super().__init__(pointer.session, pointer.mouse, pointer.mouse, self._ended, .5)
        self.lock = self.cond

    def _ended(self, state):
        with self.cond:
            self.failure = "model_unavailable"
            self.cond.notify_all()

    def enqueue_chat(self, identifier, text, locate_only):
        with self.cond:
            if self.pending or self.failure or self.held or self.committed:
                raise ValueError("Reconcile the previous message first")
            return self.update(chat_steps(identifier, text, locate_only), [], False)

    @property
    def pending(self):
        items = ([self.playing] if self.playing else []) + self.queue
        return {s.id: s.action.spec for s in items}

    def status(self):
        with self.cond:
            held = None
            if self.held or self.failure:
                held = {"id": next(iter(self.pending), None),
                        "reason": "verify_before_retry" if self.committed else self.failure or "failed"}
            return dict(done=dict(self.done), pending=list(self.pending),
                        running=self.playing.id if self.playing else None,
                        held=held, committed=self.committed)

    def update(self, actions, remove, stop):
        with self.cond:
            ids = [s.id for s in actions] + remove
            if not ids and not stop:
                return self.status()
            if stop and ids:
                raise ValueError("Stop separately from edits")
            if len(set(ids)) != len(ids) or set(ids) & self.done.keys():
                raise ValueError("Duplicate or completed id")
            if self.quit or self.session.state().phase in ENDED_PHASES:
                raise ValueError("Close the ended session first")
            if stop:
                self.lease = None
                if self.committed:
                    self.failure = "verify_before_retry"
                    # Preserve a held, possibly executed step until history is reconciled.
                    self.queue[:] = [] if self.playing else self.queue[:1]
                    self.outcome = "fail"
                    self.cond.notify_all()
                else:
                    self.failure = None
                    self.preview = None
                    self.steer(Change(), stop=True)
                if self.frame_job:
                    self.frame_job[1].set_exception(ValueError("Cancelled capture"))
                    self.frame_job = None
                self._settle()
                return self.status()
            if self.playing and self.playing.id in ids:
                raise ValueError("An executing action cannot be changed")
            if set(remove) - set(self.pending):
                raise ValueError("Unknown id")
            if self.held or self.failure:
                first = next(iter(self.pending), None)
                if first not in ids or (self.committed and first not in remove):
                    raise ValueError("Reconcile held step with history before editing")
                self.committed = self.issued = False
                self.failure = self.preview = None
            if set(ids) & ({s.id for s in self.ended} - self.pending.keys()):
                raise ValueError("Already started")
            self.steer(Change(tuple(Task(s.id, TabAction(s)) for s in actions), tuple(remove)))
            return self.status()

    def _settle(self):
        current = self.playing
        if current and not self.cond.wait_for(lambda: self.playing is not current or self.quit, 5):
            raise TimeoutError("Step still stopping")

    def begin(self, step):
        self.lease = self.outcome = None
        self.committed = self.issued = False
        if step.action.spec.action in ("locate", "pointer", "type"):
            self.preview = None
        started = super().begin(step)
        self.pointer.stopped = self.stopped
        self.cond.notify_all()
        return started

    def run_action(self, action):
        # Wait for the browser to provide an observation, never synthesize an input on timeout.
        deadline = time.monotonic() + 180
        while True:
            with self.cond:
                if self.stopped.is_set() or self.quit:
                    raise RuntimeError("stopped")
                if self.outcome == "fail":
                    raise RuntimeError("step failed")
                if self.outcome == "done":
                    self.done[self.playing.id] = action.spec.action
                    self.committed = False
                    if action.spec.action in ("locate", "wait") or not self.queue:
                        self.preview = None
                    return "done"
                if time.monotonic() >= deadline or self.session.state().phase in ENDED_PHASES:
                    self.lease = None
                    self.failure = "driver_timeout"
                    raise TimeoutError("driver unavailable")
                if not self.frame_job:
                    self.cond.wait(.1)
                    continue
                request, future = self.frame_job
                self.frame_job = None
            try:
                result = self.predict(request, self.pointer)
                self.preview = request if request["label"] == "Отправить" else None
                future.set_result(result)
            except TargetMiss as exc:
                self.preview = request if request["label"] == "Отправить" else None
                future.set_exception(exc)
            except Exception as exc:
                future.set_exception(exc)

    def frame_request(self, data):
        with self.cond:
            if not self.playing or not self.lease or self.committed or self.frame_job:
                raise ValueError("No current capture")
            spec = self.playing.action.spec
            if spec.action not in ("locate", "pointer") or spec.label != data.get("label"):
                raise ValueError("Unexpected frame")
            lease = self.lease
            if "lease" in data and data["lease"] != lease:
                raise ValueError("Stale capture")
            self.issued = False
            future = Future()
            self.frame_job = data, future
            self.cond.notify_all()
        result = future.result(timeout=320 if hasattr(self.pointer,'ensure_server') else 78)
        with self.cond:
            if self.lease != lease or self.quit:
                raise ValueError("Cancelled capture")
            self.issued = True
        return result

    def request(self, data):
        with self.cond:
            op = data["op"]
            if op == "next":
                self.cond.wait_for(lambda: self.playing or self.held or not self.queue
                                   or self.failure or self.quit, 55)
                if self.lease or self.held or self.failure or not self.playing or self.quit:
                    return self.status()
                self.lease = secrets.token_urlsafe(16)
                return dict(step=self.playing.action.spec.model_dump(exclude_none=True), lease=self.lease)
            if not self.lease or self.lease != data.get("lease") or not self.playing:
                raise ValueError("Expired step")
            spec = self.playing.action.spec
            if op == "commit" and not self.committed and spec.action in ("type", "key", "pointer"):
                if spec.action == "pointer" and not self.issued:
                    raise ValueError("No Dexter point")
                self.committed = True
                return {"ok": True}
            if op == "fail":
                reason = data.get("reason")
                self.failure = reason if reason in ("duplicate", "changed", "miss", "capture",
                    "login", "wait", "timeout", "unavailable") else "failed"
            elif op != "done" or not (self.committed or spec.action == "wait"
                                      or spec.action == "locate" and self.issued):
                raise ValueError("Invalid transition")
            self.outcome, self.lease = op, None
            self.cond.notify_all()
            self._settle()
            return self.status()
