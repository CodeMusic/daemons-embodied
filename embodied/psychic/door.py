"""The body's own door: a small local HTTP door onto the body program (the design book, Part 8).

    GET  /body/sheet        the sheet
    GET  /body/status       cell, posture, who is in it, what it is doing
    GET  /body/repertoire   every action, with its record and its trust
    POST /body/do           one action, through the gate          {"name": "WAG", "args": {}}
    POST /body/say          a line with actions in braces, performed   {"line": "Hello! {WAG}"}
    POST /body/stop         the reflex

**It answers the body itself always** (a caller on this computer's own loopback), **and the house's network only to
a caller holding the body's key** (`Authorization: Bearer <key>`). The key is kept in the body's own configuration
folder, never in the repository. **`stop` alone needs no key**: anyone in the room may stop it.

Nothing a caller sends reaches the driver: a name and its arguments go to the gate, a line to the reader, and both
are checked there as a model's words are. A request's body is at most `MAX_BODY` bytes of JSON.

**Whose words they are**: do and say take `"by": "person"` from a caller passing on what a person typed, tapped or
said outright. Without it they are a model's, and two minds must agree to each action (B-40); `"asked"` is what was
said to the daemon, for them to read. The field is the caller's own code's to set: no model's words reach it.

`Door.answer` is the whole of it, with no network, so it can be tested; `serve` puts it on a port.
"""

from __future__ import annotations

import dataclasses
import hmac
import ipaddress
import json
import logging
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping

from ..basal_ganglia.keys import MODEL, PERSON
from ..cerebellum.manner import MOODS
from ..clock import Clock

log = logging.getLogger(__name__)

MAX_BODY = 16 * 1024
WAIT_S = 30.0  # the longest /body/do waits for its action before answering
READ_RATE = 15.0  # DRAFT: characters a second, for a line said by a voice that is not built yet


def plain(value: Any) -> Any:
    """A record as JSON can carry it."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value) if f.name != "folder"}
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return [plain(v) for v in sorted(value)]
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, (bytes, bytearray)):
        return None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


class TimedVoice:
    """Until the voice is built (the turn's `voice/`), a line takes as long as it would take to say, is heard by
    nobody, and can be cut. What the performer remembers is what this lets through."""

    def __init__(self, clock: Clock | None = None, rate: float = READ_RATE):
        self._clock = clock or Clock()
        self._rate = rate
        self._cut = threading.Event()
        self.level = 1.0
        self.lines: list[str] = []

    def say(self, text: str) -> str:
        self._cut.clear()
        until = self._clock.now() + len(text) / self._rate
        while self._clock.now() < until:
            if self._cut.is_set():
                return ""
            self._clock.sleep(min(0.05, until - self._clock.now()))
        self.lines.append(text)
        return text

    def duck(self, level: float) -> None:
        self.level = level

    def cut(self) -> None:
        self._cut.set()


def loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address.split("%")[0]).is_loopback
    except ValueError:
        return False


class Door:
    def __init__(self, program: Any, key: str | None = None, voice: Any = None, daemon: str | None = None):
        """`program` is the body program (embodied/program.py). `key` is the body's key, from its configuration
        folder; without one the house is never answered. `daemon` is the name of who is in the body, if anyone."""
        self.program = program
        self._key = key or None
        self.voice = voice or TimedVoice(program.clock)
        self.daemon = daemon
        self._saying = threading.Lock()
        self._performer: Any = None  # whoever is performing a line just now
        program.reflex.hook(self._halt)  # STOP, from any of its sources, ends the line

    # --------------------------------------------------------------------------------------------- asking

    def allowed(self, path: str, client: str, headers: Mapping[str, str]) -> bool:
        if path == "/body/stop" or loopback(client):
            return True
        if not self._key:
            return False
        given = ""
        for k, v in headers.items():
            if k.lower() == "authorization" and isinstance(v, str) and v.startswith("Bearer "):
                given = v[len("Bearer "):].strip()
        return bool(given) and hmac.compare_digest(given.encode(), self._key.encode())

    def answer(self, method: str, path: str, client: str, headers: Mapping[str, str] | None = None,
               body: bytes = b"") -> tuple[int, dict[str, Any]]:
        """One request: its status and its JSON."""
        path = path.split("?", 1)[0].rstrip("/") or "/"
        routes = {
            ("GET", "/body/sheet"): self._sheet,
            ("GET", "/body/status"): self._status,
            ("GET", "/body/repertoire"): self._repertoire,
            ("POST", "/body/do"): self._do,
            ("POST", "/body/say"): self._say,
            ("POST", "/body/stop"): self._stop,
        }
        route = routes.get((method, path))
        if route is None:
            known = any(p == path for _, p in routes)
            return (405, {"error": "not that way"}) if known else (404, {"error": "no such door"})
        if not self.allowed(path, client, headers or {}):
            return 401, {"error": "the body's key is needed from the house"}
        if method == "POST" and path != "/body/stop":
            if len(body) > MAX_BODY:
                return 413, {"error": "too much"}
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                return 400, {"error": "the body of a request is JSON"}
            if not isinstance(data, dict):
                return 400, {"error": "the body of a request is a JSON object"}
            if data.get("by", MODEL) not in (MODEL, PERSON):
                return 400, {"error": "'by' is model or person"}
            if not isinstance(data.get("asked", ""), str) or len(data.get("asked", "")) > 2000:
                return 400, {"error": "'asked' is what was said to it"}
            return route(data)
        return route({})

    # ---------------------------------------------------------------------------------------------- routes

    def _sheet(self, _: dict) -> tuple[int, dict]:
        return 200, plain(self.program.sheet)

    def _status(self, _: dict) -> tuple[int, dict]:
        p = self.program
        try:
            s = p.body.status()
            cell = {"v": s.cell_v, "percent": s.cell_percent}
            heat_c, upright, moving = s.heat_c, s.upright, sorted(s.moving)
        except Exception:
            cell, heat_c, upright, moving = None, None, None, []
        return 200, {
            "body": p.sheet.body,
            "in": self.daemon,
            "posture": p.engine.posture,
            "doing": p.doing,
            "moving": moving,
            "cell": cell,
            "heat_c": heat_c,
            "upright": upright,
            "roam": p.gate.roam,
            "low_cell": p.gate.low_cell,
            "resting": p.gate.resting,
            "feeling": plain(p.feeling),
            "minds": p.gate.keys.held,  # are there two to agree with what a model proposes?
            "saying": self._saying.locked(),
            "asking": p.gate.asker.question,  # ASK FIRST's open question, or None
        }

    def _repertoire(self, _: dict) -> tuple[int, dict]:
        rep = self.program.repertoire
        actions = []
        for a in rep.actions:
            record = plain(a)
            record["trusted"] = rep.trusted(a.name)
            record["pinned"] = rep.ledger.of(a.name).pinned
            actions.append(record)
        return 200, {"actions": actions}

    def _do(self, data: dict) -> tuple[int, dict]:
        name, args = data.get("name"), data.get("args", {})
        if not isinstance(name, str) or not 0 < len(name) <= 64:
            return 400, {"error": "'name' is an action's name"}
        if not isinstance(args, dict) or not all(
            isinstance(k, str) and (isinstance(v, str) or (isinstance(v, (int, float)) and not isinstance(v, bool)))
            for k, v in args.items()
        ):
            return 400, {"error": "'args' is a table of names and numbers or words"}
        handle = self.program.do(name, args, written=f"{name} {args}" if args else name,
                                 by=data.get("by", MODEL), asked=data.get("asked", ""))
        done = handle.wait(WAIT_S)
        if done is None:
            return 202, {"name": handle.name, "outcome": "still going"}
        return 200, {"name": done.name, "ran": done.ran, "outcome": done.outcome, "reading": plain(done.reading)}

    def _say(self, data: dict) -> tuple[int, dict]:
        line = data.get("line")
        if not isinstance(line, str) or not line.strip() or len(line) > 2000:
            return 400, {"error": "'line' is words, with actions in braces"}
        from turn.performance.perform import Performer  # the turn is the body program's client; this is its door

        if not self._saying.acquire(blocking=False):
            return 409, {"error": "it is saying something already"}
        try:
            self._performer = Performer(self.voice, self.program, self.program.repertoire.actions, MOODS,
                                        by=data.get("by", MODEL), asked=data.get("asked", ""))
            out = self._performer.perform([line])
        finally:
            self._performer = None
            self._saying.release()
        return 200, {
            "said": out.said,
            "done": out.done,
            "asked": None if out.asked is None else {"name": out.asked[0], "reading": plain(out.asked[1])},
            "cut": out.cut,
            "dropped": out.dropped,
        }

    def _stop(self, _: dict) -> tuple[int, dict]:
        self.program.reflex.pull("phone")
        return 200, {"stopped": True}

    def _halt(self) -> None:
        performer = self._performer
        if performer is not None:
            performer.halt()

    # ------------------------------------------------------------------------------------------- serving

    def serve(self, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
        """Put the door on a port (0 for any free one), on a thread of its own. `server_address` says where."""
        door = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "body/1"

            def _go(self) -> None:
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    n = -1
                if n < 0 or n > MAX_BODY:
                    status, out = 413, {"error": "too much"}
                else:
                    body = self.rfile.read(n) if n else b""
                    status, out = door.answer(self.command, self.path, self.client_address[0], dict(self.headers), body)
                payload = json.dumps(out).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _go

            def log_message(self, fmt: str, *args: Any) -> None:
                log.debug("door: " + fmt, *args)

        server = ThreadingHTTPServer((host, port), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, name="body-door", daemon=True).start()
        return server
