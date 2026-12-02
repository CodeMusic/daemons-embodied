"""Installing the body program on a body (B-37): tools/install.sh, tools/service/. The scripts run on a body over
SSH and cannot run here; what can be proved here is that they parse, that the service runs the very command the body
program takes, and that nothing in them names a network."""

from __future__ import annotations

import configparser
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

import bodies
from tools import bodyd

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "tools" / "service"
SCRIPTS = [ROOT / "tools" / "install.sh", SERVICE / "setup.sh", SERVICE / "daemons-tailscale"]


def unit(name: str) -> configparser.ConfigParser:
    c = configparser.ConfigParser(interpolation=None, strict=False)
    c.optionxform = str
    c.read(SERVICE / name, encoding="utf-8")
    return c


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_each_script_parses_and_runs_as_itself(script):
    assert os.access(script, os.X_OK)
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0


def test_the_body_service_runs_what_bodyd_takes(tmp_path):
    """The unit's command line, with service.env as setup.sh writes it, is one bodyd accepts and runs."""
    u = unit("daemons-body@.service")
    s = u["Service"]
    assert s["User"] == "%i" and s["Restart"] == "always" and s["KillSignal"] == "SIGTERM"
    w = bodies.without_hardware()[0]
    env = {"WRAPPER": w.folder.name, "HOST": "127.0.0.1", "PORT": "0", "OPTIONS": ""}
    line = s["ExecStart"].replace("/home/%i/.config/daemons-body", str(tmp_path / "state"))
    line = re.sub(r"\$\{(\w+)\}", lambda m: env[m.group(1)], line).replace("$OPTIONS", env["OPTIONS"])
    argv = shlex.split(line)
    assert argv[:3] == ["/usr/bin/python3", "-m", "tools.bodyd"]
    args = argv[3:]
    args[0] = str(w.folder)  # wrappers/<name>, from the repository's root, as WorkingDirectory makes it
    assert bodyd.main(args, wait=lambda done: None) == 0


def test_the_turn_comes_after_the_body_and_is_its_client():
    s = unit("daemons-turn@.service")
    assert "daemons-body@%i.service" in s["Unit"]["After"]
    assert "127.0.0.1" in s["Service"]["ExecStart"]  # it reaches the door on its own body, never over a network


def test_tailscale_is_capped():
    s = unit("tailscaled-cap.conf")["Service"]
    assert s["MemoryMax"] and s["MemoryHigh"] and "GOMEMLIMIT" in s["Environment"]


def install(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(ROOT / "tools" / "install.sh"), *args], capture_output=True, text=True, cwd=ROOT)


def test_a_dry_run_says_what_it_would_do_and_touches_nothing():
    name = bodies.without_hardware()[0].folder.name
    out = install("someone@somebody", name, "--dry-run")
    assert out.returncode == 0
    assert "someone@somebody:daemons-embodied" in out.stdout
    assert f"setup.sh $USER {name} 127.0.0.1 4780 0" in out.stdout  # this body alone, unless --house; Tailscale off
    house = install("a@b", name, "--dry-run", "--house", "--tailscale", "--option", "powered=false")
    assert "0.0.0.0 4780 1 --option powered=false" in house.stdout


def test_a_body_and_its_wrapper_are_both_named():
    assert install("a@b").returncode == 2  # no wrapper: no kind of body is assumed
    out = install("a@b", "nothing", "--dry-run")
    assert out.returncode != 0 and "no wrapper" in out.stderr


def test_setup_needs_root():
    out = subprocess.run(["bash", str(SERVICE / "setup.sh"), "u", "w", "127.0.0.1", "4780", "0"],
                         capture_output=True, text=True)
    if os.geteuid() == 0:
        pytest.skip("run as root")
    assert out.returncode == 1 and "sudo" in out.stderr


def test_nothing_installed_names_a_network():
    """The body program never names a tailnet or a house address: only this body (127.0.0.1) or every way in."""
    for f in [*SCRIPTS, *SERVICE.iterdir()]:
        text = f.read_text(encoding="utf-8")
        for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
            assert ip in ("127.0.0.1", "0.0.0.0"), f"{f.name} names {ip}"
        assert ".ts.net" not in text and ".local" not in text, f.name


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed here")
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_shellcheck(script):
    assert subprocess.run(["shellcheck", "-S", "error", str(script)]).returncode == 0
