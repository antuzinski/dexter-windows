"""Validated actions for the bound Edge player."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    action: Literal["type", "key", "locate", "pointer", "wait"]
    text: str = Field(default="", max_length=8192)
    label: Literal["Отправить", "Войти", "Войти и попробовать", "Продолжить", "Меню"] | None = None
    key: Literal["Home", "End", "ArrowLeft", "ArrowRight"] | None = None
    timeout_ms: int = Field(default=10000, ge=100, le=60000)

    @model_validator(mode="after")
    def check_fields(self):
        if (self.action in ("locate", "pointer")) != bool(self.label):
            raise ValueError("Specify label only for locate or pointer")
        if (self.action == "key") != bool(self.key):
            raise ValueError("Specify key only for key")
        needs_text = self.action in ("type", "wait") or self.label == "Отправить"
        if needs_text != bool(self.text.strip()):
            raise ValueError("Specify exact text for type, wait or send")
        return self


def chat_steps(identifier, text, locate_only=False):
    if type(locate_only) is not bool or not isinstance(identifier, str):
        raise ValueError("Invalid message request")
    steps = [Step(id=identifier+"-type", action="type", text=text),
             Step(id=identifier+"-send", action="locate" if locate_only else "pointer",
                  label="Отправить", text=text)]
    if not locate_only:
        steps.append(Step(id=identifier+"-check", action="wait", text=text, timeout_ms=20000))
    return steps
