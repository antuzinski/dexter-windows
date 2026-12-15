"""Short-lived loopback transport for Edge button crops. Never sends input to Edge."""

import json
import base64
import math
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Lock, Thread
import sys
import atexit

from edge_pointer import TargetMiss, EdgePointer
from edge_queue import Step, chat_steps
from player_edge import EdgePlayer, button_image
from edge_visibility import CaptureWindow


PAGE = """<!doctype html>
<html lang="ru"><meta charset="utf-8"><title>Dexter</title>
<label>Кадр Dexter <textarea autocomplete="off" spellcheck="false"></textarea></label>
<pre role="status">Готов</pre>
<button type="button">Завершить</button>
<script>
const field = document.querySelector('textarea');
const result = document.querySelector('pre');
async function submit(body) {
    field.disabled = true;
    field.value = '';
    result.textContent = 'Обработка';
    try {
        const response = await fetch(location.pathname, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body
        });
        result.textContent = JSON.stringify(await response.json());
    } catch {
        result.textContent = '{"error":"disconnected"}';
    } finally {
        field.disabled = false;
    }
}
field.addEventListener('input', () => { if (field.value) submit(field.value); });
document.querySelector('button').onclick = () => submit('{"stop":true}');
</script></html>"""


def rectangle(value):
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError("Expected a rectangle")
    if not all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 65536 for v in value):
        raise ValueError("Invalid coordinates")
    return value


def predict(request, pointer):
    label = request.get("label")
    if label not in ("Отправить", "Войти", "Войти и попробовать", "Продолжить", "Меню"):
        raise ValueError("Unsupported button")
    data = request["data"]
    if not isinstance(data, str) or not data.startswith("/9j/"):
        raise ValueError("Expected a JPEG crop")
    return pointer.predict(rectangle(request["rect"]), clip=rectangle(request["clip"]),
                      frame=data, label=None if label == "Отправить" else label)


def report(queue):
    with queue.lock:
        state = queue.status()
        if state["held"]:
            return {"status": "held", **state["held"]}, button_image(queue.preview) if queue.preview else None
        if state["running"] or state["pending"]:
            return {"status": "running", "step": state["running"]}, None
        return {"status": "idle", "steps": len(state["done"])}, None


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        # Keep the temporary URL and request contents out of access logs.
        pass

    def allowed(self):
        return (self.path == self.server.route and
                self.headers.get("Host") == self.server.host)

    def reply(self, body, status=200):
        is_page = isinstance(body, str)
        content = (body if is_page else json.dumps(body)).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8" if is_page else "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if not self.allowed():
            return self.reply({"error": "unknown"}, 404)
        self.reply(PAGE)

    def do_POST(self):
        if (not self.allowed() or self.headers.get("Origin") != "http://" + self.server.host
                or self.headers.get_content_type() != "application/json"):
            return self.reply({"error": "denied"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 512 * 1024:
                raise ValueError("Invalid request length")
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError("Expected a request object")
            if request == {"stop": True}:
                self.reply({"stopped": True})
                self.server.stopped.set()
                return
            with self.server.inference:
                self.server.last_use = time.monotonic()
                if self.server.stopped.is_set():
                    raise ValueError("Closed")
                if request.get("op") == "report" and self.server.standalone:
                    prediction, preview = report(self.server.queue)
                    if preview and request.get("image") is True:
                        prediction["jpeg"] = base64.b64encode(preview).decode("ascii")
                elif request.get("op") == "chat" and self.server.standalone:
                    prediction = self.server.queue.enqueue_chat(request["id"], request["text"],
                                                                request.get("locate_only", False))
                elif request.get("op") == "act" and self.server.standalone:
                    prediction = self.server.queue.update(
                        [Step.model_validate(item) for item in request["actions"]], [], False)
                elif request.get("op") == "restore_for_capture":
                    queue = self.server.queue
                    with queue.lock:
                        if (not queue.lease or queue.lease != request.get("lease") or queue.committed
                                or next(iter(queue.pending.values())).action not in ("locate", "pointer")):
                            raise ValueError("No matching capture in progress")
                        prediction = {"restored": self.server.window.restore(request["title"], queue.lease)}
                elif request.get("op") == "finish_capture" and request.get("lease"):
                    prediction = {"minimized": self.server.window.release(request["lease"])}
                elif "op" in request:
                    prediction = self.server.queue.request(request)
                else:
                    prediction = self.server.queue.frame_request(request)
        except TargetMiss:
            return self.reply({"error": "miss"})
        except (ValueError, KeyError, TypeError, OSError, OverflowError):
            return self.reply({"error": "invalid_frame"}, 400)
        except Exception as error:
            print("Dexter session failed:", type(error).__name__, file=sys.stderr, flush=True)
            return self.reply({"error": "model_unavailable"}, 503)
        self.reply(prediction)


class Relay(ThreadingHTTPServer):
    def __init__(self, standalone=False, pointer=None):
        super().__init__(("127.0.0.1", 0), Handler)
        self.route = "/" + secrets.token_urlsafe(24)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.url = "http://" + self.host + self.route
        self.standalone = standalone
        self.inference = Lock()
        self.stopped = Event()
        self.timeout = 0.5
        self.last_use = time.monotonic()
        self.pointer = pointer if pointer is not None else EdgePointer()
        self.pointer.connect()
        self.queue = EdgePlayer(self.pointer, predict)
        self.window = CaptureWindow()
        self.thread = Thread(target=self.run, daemon=True)

    def run(self):
        try:
            last_ping = time.monotonic()
            while not self.stopped.is_set() and time.monotonic() - self.last_use < 600:
                self.handle_request()
                if self.window.active:
                    with self.inference:
                        self.window.expire()
                if time.monotonic() - last_ping > 10:
                    if self.pointer.session:
                        self.pointer.session.keepalive()
                    last_ping = time.monotonic()
        finally:
            self.stopped.set()
            self.pointer.stopped.set()
            self.server_close()
            with self.inference:
                self.window.release()
                try:
                    self.queue.shutdown()
                finally:
                    self.pointer.close()

    def finish(self):
        self.stopped.set()
        self.pointer.stopped.set()
        self.thread.join(timeout=10)
        if self.thread.is_alive():
            raise TimeoutError("Dexter closing")


class Harness:
    def __init__(self):
        from threading import RLock
        self.lock = RLock()
        self.server = None

    def act(self, actions, remove, stop):
        with self.lock:
            if not self.server or self.server.stopped.is_set():
                if stop:
                    return {"closed": True}
                if self.server:
                    self.server.finish()
                self.server = Relay()
                self.server.thread.start()
            relay = self.server
            relay.last_use = time.monotonic()
            status = relay.queue.update(actions, remove, stop)
            session = relay.pointer.session
            return dict(relay_url=relay.url, predictions=relay.pointer.calls, restore_for_capture=True,
                        player="dexter_base", report="on_error",
                        model_state=session.state().phase.value if session else "awaiting_frame",
                        **status)

    def chat(self, identifier, text, locate_only):
        chat_steps(identifier, text, locate_only)
        with self.lock:
            state = self.act([], [], False)
            self.server.queue.enqueue_chat(identifier, text, locate_only)
            return {"status": "queued", "id": identifier, "relay_url": state["relay_url"]}

    def report(self):
        with self.lock:
            if not self.server:
                return {"status": "closed"}, None
            return report(self.server.queue)

    def close(self):
        with self.lock:
            if not self.server:
                return {"closed": True}
            self.server.finish()
            result = dict(closed=True, predictions=self.server.pointer.calls, **self.server.queue.status())
            self.server = None
            return result


harness = Harness()
atexit.register(harness.close)
