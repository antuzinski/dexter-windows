"""Foreground-only Windows binding for Dexter PRs 3 and 10. Never used by Edge."""

import time
from typing import Literal

import win32gui as gui
from dexter_base.player import Change, Key, Player, Pointer, Step, Type, Wait
from dexter_win import WinDesktop, WinFrameSource, WinUserMouse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from versions import DEXTER
from vla_client.session import (
    ENDED_PHASES,
    EndRule,
    FixedEndpoint,
    PointerHow,
    ThinSession,
)
from vla_protocol import Platform


class WindowsStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    action: Literal["pointer", "type", "key", "wait"]
    instruction: str = Field(default="", max_length=1024)
    text: str = Field(default="", max_length=4096)
    keys: list[str] = Field(default_factory=list, max_length=6)
    seconds: float = Field(default=0, ge=0, le=20)
    end: Literal["release", "status"] = "release"
    timeout_s: float = Field(default=15, gt=0, le=60)

    @model_validator(mode="after")
    def validate_action(self):
        for kind, field in (
            ("pointer", self.instruction.strip()),
            ("type", self.text),
            ("key", self.keys),
            ("wait", self.seconds),
        ):
            if bool(field) != (self.action == kind):
                raise ValueError("Supply exactly the matching action argument")
        return self

    def build(self, rect):
        if self.action == "pointer":
            task = Pointer(self.instruction, rect, self.timeout_s, EndRule(self.end))
        elif self.action == "type":
            task = Type(self.text)
        elif self.action == "key":
            task = Key(self.keys)
        else:
            task = Wait(self.seconds)
        return Step(self.id, task)


class ScopedDesktop(WinDesktop):
    def __init__(self, target):
        self.target = target
        self.cancel = None
        super().__init__()

    def check_input(self):
        if self.cancel and self.cancel.is_set():
            raise RuntimeError("Input stopped")
        self.target.check()

    def display_rects(self):
        return (self.target.visible,)

    def list_windows(self):
        return ()

    def apply(self, command):
        self.check_input()
        p, r = command.position, self.target.visible
        if not (r.x <= p.x < r.x + r.w and r.y <= p.y < r.y + r.h):
            raise RuntimeError("Outside target")
        if gui.GetAncestor(gui.WindowFromPoint((p.x, p.y)), 2) != self.target.hwnd:
            raise RuntimeError("Target obstructed")
        super().apply(command)

    def type_text(self, text, stopped):
        for char in text:
            if stopped.is_set():
                raise RuntimeError("Input stopped")
            self.check_input()
            super().type_text(char)

    def press_keys(self, keys, stopped):
        if stopped.is_set():
            raise RuntimeError("Input stopped")
        self.check_input()
        super().press_keys(keys)


class CheckedFrames(WinFrameSource):
    def __init__(self, target):
        super().__init__()
        self.target = target

    def newest(self, rect):
        self.target.check()
        data = super().newest(rect)
        self.target.check()
        return data


class WindowsPlayer(Player):
    def run_action(self, action):
        self.session.desktop.cancel = self.stopped
        self.session.desktop.check_input()
        if isinstance(action, Pointer):
            result = action.play(self.session, self.stopped)
            if result.how not in (PointerHow.RELEASED, PointerHow.COMPLETE):
                raise RuntimeError(result.how.value)
            return result.how.value
        return super().run_action(action)


def play_batch(target, actions, timeout_s):
    if not actions or len({a.id for a in actions}) != len(actions):
        raise ValueError("Supply at least one action, with unique IDs")
    if not 0 < timeout_s <= 100:
        raise ValueError("timeout_s must be in (0,100]")
    tasks = tuple(a.build(target.visible) for a in actions)
    target.check()
    desktop = ScopedDesktop(target)
    frames = CheckedFrames(target)
    session = ThinSession(
        FixedEndpoint("ws://127.0.0.1:8765/ws", None), desktop, frames, Platform.WINDOWS, DEXTER
    )
    player = watch = None
    try:
        session.open()
        player = WindowsPlayer(session, desktop, desktop, lambda state: None, 0.25)
        watch = WinUserMouse(player.user_mouse)
        watch.start()
        if not watch.hook:
            raise RuntimeError("Could not monitor mouse takeover")
        target.check()
        player.steer(Change(tasks))
        deadline = time.monotonic() + timeout_s
        with player.cond:
            while player.batch_active() or player.queue:
                if player.took_control or player.held or session.state().phase in ENDED_PHASES:
                    break
                if time.monotonic() >= deadline:
                    break
                player.cond.wait(0.1)
            blocked = player.took_control or player.held or len(player.ended) != len(tasks)
            return {
                "status": "verify_before_retry" if blocked else "executed",
                "steps_started": len(player.ended) + int(bool(player.playing)),
                "verify_result": True,
            }
    finally:
        try:
            if player:
                player.shutdown()
        finally:
            try:
                if watch:
                    watch.stop()
            finally:
                session.close()
