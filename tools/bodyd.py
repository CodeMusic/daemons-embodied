"""The body program as a service: one small process that holds the hardware (the design book, Part 3; B-10).

    python3 -m tools.bodyd wrappers/<body> --state ~/.config/daemons-body          # this computer only
    python3 -m tools.bodyd wrappers/<body> --state ... --host 0.0.0.0 --port 4780   # and the house, with the key
    python3 -m tools.bodyd wrappers/<body> --option standin=true                    # an option of its own driver

It has nothing to do with audio or models. It loads the wrapper, checks its repertoire whole, connects the driver and
**settles the body before anything else**, starts the senses' loop and puts the door on its port. Stopped (a signal,
or anything that ends it), it halts, settles and lets go of the hardware; the system restarts it (B-37's service
file), and it **starts settled** again.

The state folder is the body's own, outside the repository: its ledger of what it has learned, the gate's log, and
`key`, the body's key for callers from the house. A key is made there, readable by this user alone, the first time
the door is opened to the house; it is never printed.
"""

from __future__ import annotations

import argparse
import logging
import os
import secrets
import signal
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from embodied import wrapper
from embodied.basal_ganglia.repertoire import Ledger, Repertoire
from embodied.cerebellum.idle import Layer
from embodied.clock import Clock
from embodied.driver import Checked
from embodied.program import BodyProgram
from embodied.psychic.door import Door
from embodied.senses.feel import Senses

log = logging.getLogger("bodyd")

PORT = 4780  # the door's port
KEY_FILE = "key"


def key_in(state: Path, make: bool) -> str | None:
    """The body's key from its state folder; made there (owner only) if asked and there is none yet."""
    path = state / KEY_FILE
    if path.is_file():
        return path.read_text(encoding="utf-8").strip() or None
    if not make:
        return None
    state.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(secrets.token_urlsafe(32) + "\n")
    return path.read_text(encoding="utf-8").strip()


@dataclass
class Service:
    program: BodyProgram
    door: Door
    server: Any
    senses: Senses
    driver: Any
    idle: Layer | None = None

    @property
    def address(self) -> tuple[str, int]:
        return self.server.server_address[:2]

    def close(self) -> None:
        """Halt, settle, and let go: the door first, so nothing new arrives."""
        try:
            self.server.shutdown()
            self.server.server_close()
        finally:
            self.senses.close()
            if self.idle is not None:
                self.idle.close()
            try:
                self.program.reflex.stop()
                self.program.settle()
            finally:
                self.driver.close()


def start(folder: str | Path, state: str | Path | None = None, host: str = "127.0.0.1", port: int = PORT,
          options: Mapping[str, Any] | None = None, clock: Clock | None = None, daemon: str | None = None,
          senses: bool = True, idle: bool = False) -> Service:
    """Bring the body program up: wrapper, repertoire, driver connected and settled, senses, door."""
    w = wrapper.load(folder)
    state = Path(state).expanduser() if state is not None else None
    house = host not in ("127.0.0.1", "::1", "localhost")
    key = key_in(state, make=house) if state is not None else None
    if house and not key:
        raise SystemExit("the door is opened to the house only with a state folder to keep the body's key in")
    driver = w.driver(**dict(options or {}))
    body = Checked(w.sheet, driver)
    ledger = Ledger(state / "ledger.json" if state is not None else None)
    repertoire = Repertoire(w.sheet, w.driver_class.natives, ledger=ledger)
    clock = clock or Clock()
    program = BodyProgram(
        w.sheet, body, repertoire, clock=clock,
        log_path=str(state / "gate.jsonl") if state is not None else None,
    )
    body.connect()
    try:
        program.settle()  # it starts settled, whatever it was doing when it last stopped
        layer = Layer(program) if idle else None
        feel = Senses(program, clock, heard=layer.notice if layer else None)
        if senses:
            feel.start()
        door = Door(program, key=key, daemon=daemon)
        server = door.serve(host, port)
        if layer is not None:
            layer.start()
    except BaseException:
        body.close()
        raise
    return Service(program, door, server, feel, body, layer)


def main(argv: list[str] | None = None, wait: Callable[[threading.Event], None] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m tools.bodyd", description="The body program, as a service.")
    parser.add_argument("wrapper", help="the body's wrapper folder")
    parser.add_argument("--state", help="the body's own state folder (its ledger, the gate's log, its key)")
    parser.add_argument("--host", default="127.0.0.1", help="where the door listens; this computer by default")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--daemon", help="the name of who is in the body, if anyone")
    parser.add_argument("--idle", action="store_true",
                        help="the idle layer: breathing, a glance, a sway (off until a body has been on the bench)")
    parser.add_argument("--option", action="append", default=[], metavar="KEY=VALUE",
                        help="an option of this body's own driver")
    args = parser.parse_args(argv)
    options: dict[str, str] = {}
    for pair in args.option:
        k, eq, v = pair.partition("=")
        if not eq or not k:
            parser.error(f"an option is KEY=VALUE, and '{pair}' is not")
        options[k] = v
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    service = start(args.wrapper, args.state, args.host, args.port, options, daemon=args.daemon, idle=args.idle)
    host, port = service.address
    log.info("the body is settled; its door is at http://%s:%d/body/status", host, port)
    done = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    try:
        (wait or (lambda e: e.wait()))(done)
    finally:
        service.close()
        log.info("halted and settled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
