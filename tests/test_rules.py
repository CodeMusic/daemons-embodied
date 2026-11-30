"""The rules the design fixes, held by reading the code itself (CLAUDE.md, "Rules the design fixes")."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}


def code_files(*under: str) -> list[Path]:
    roots = [ROOT / u for u in under] if under else [ROOT]
    return sorted(p for r in roots for p in r.rglob("*.py") if not SKIP & set(p.relative_to(ROOT).parts))


def text_files() -> list[Path]:
    kinds = {".py", ".md", ".yaml", ".yml", ".toml", ".txt", ".html", ".js", ".css", ".json", ".sh", ".service"}
    return sorted(
        p for p in ROOT.rglob("*") if p.is_file() and p.suffix in kinds and not SKIP & set(p.relative_to(ROOT).parts)
    )


def _called_names(tree: ast.AST, bare: bool = True, dotted: bool = True):
    """Every call's name: `name(...)` when bare, `something.name(...)` when dotted."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if bare and isinstance(f, ast.Name):
                yield f.id, node
            elif dotted and isinstance(f, ast.Attribute):
                yield f.attr, node


def test_no_eval_and_no_shell_anywhere():
    """Rule 1: nothing a model wrote ever reaches a driver. There is no eval and no shell for it to reach."""
    builtins = {"eval", "exec", "compile", "__import__"}  # as bare calls; re.compile is not one
    shells = {"system", "popen", "spawnl", "spawnv", "execv", "execl", "startfile"}  # as os.something
    banned_modules = {"subprocess", "pty", "commands", "pickle", "marshal", "shelve"}
    found = []
    for file in code_files("embodied", "turn", "wrappers", "tools"):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        for name, node in _called_names(tree, dotted=False):
            if name in builtins:
                found.append(f"{file.relative_to(ROOT)}:{node.lineno} calls {name}()")
        for name, node in _called_names(tree, bare=False):
            if name in shells:
                found.append(f"{file.relative_to(ROOT)}:{node.lineno} calls .{name}()")
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                if n in banned_modules:
                    found.append(f"{file.relative_to(ROOT)}:{node.lineno} imports {n}")
    assert found == []


def test_yaml_is_only_ever_read_as_data():
    found = []
    for file in code_files():
        for name, node in _called_names(ast.parse(file.read_text(encoding="utf-8"))):
            if name in {"load", "load_all", "unsafe_load", "full_load"} and isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "yaml":
                    found.append(f"{file.relative_to(ROOT)}:{node.lineno} calls yaml.{name}()")
    assert found == []


def test_command_is_reachable_from_no_action():
    """`command(raw)` is for a developer's own code. Nothing in the repository calls it."""
    found = []
    for file in code_files("embodied", "turn", "wrappers", "tools"):
        for name, node in _called_names(ast.parse(file.read_text(encoding="utf-8"))):
            if name == "command":
                found.append(f"{file.relative_to(ROOT)}:{node.lineno}")
    assert found == []


def test_the_word_is_spelled_one_way():
    """DAEMONS is said DAY-mons, and the other spelling of the word is never written."""
    other = "de" + "mon"
    found = [str(f.relative_to(ROOT)) for f in text_files() if other in f.read_text(encoding="utf-8").lower()]
    assert found == []


# ---------------------------------------------------------------------------- rule 5: one folder a body


def kinds() -> set[str]:
    """Every kind of body the repository holds: each wrapper's folder, and the `body` its sheet gives.
    The one to copy is not a kind."""
    names: set[str] = set()
    for folder in sorted(p for p in (ROOT / "wrappers").iterdir() if p.is_dir() and p.name[0] not in "_."):
        names.add(folder.name.lower())
        try:
            raw = yaml.safe_load((folder / "sheet.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get("body"), str):
            names.add(raw["body"].lower())
    return names


def _words(text: str) -> set[str]:
    """Every word in a name or a string, and every run of words written together: `PiDogDriver` holds
    pi, dog, driver, pidog, dogdriver and pidogdriver."""
    found: set[str] = set()
    for piece in re.split(r"[^A-Za-z0-9]+", text):
        parts = [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", piece)]
        for i in range(len(parts)):
            for j in range(i + 1, len(parts) + 1):
                found.add("".join(parts[i:j]))
    return found


def names_a_kind(source: str, kinds: set[str]) -> list[tuple[int, str]]:
    """Each place this code names a kind of body: in a name of its own, or in a string that is not a
    docstring. Comments and docstrings may say what they like; what runs may not."""
    tree = ast.parse(source)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    found = []
    for node in ast.walk(tree):
        texts: list[str] = []
        if isinstance(node, ast.Name):
            texts = [node.id]
        elif isinstance(node, ast.Attribute):
            texts = [node.attr]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            texts = [node.name]
        elif isinstance(node, ast.arg):
            texts = [node.arg]
        elif isinstance(node, ast.keyword) and node.arg:
            texts = [node.arg]
        elif isinstance(node, ast.alias):
            texts = [node.name, node.asname or ""]
        elif isinstance(node, ast.ImportFrom) and node.module:
            texts = [node.module]
        elif isinstance(node, ast.Constant) and id(node) not in docstrings:
            if isinstance(node.value, str):
                texts = [node.value]
            elif isinstance(node.value, bytes):
                texts = [node.value.decode("utf-8", "replace")]
        for text in texts:
            for kind in sorted(kinds & _words(text)):
                found.append((getattr(node, "lineno", 0), kind))
    return sorted(set(found))


def test_a_kind_of_body_is_found_wherever_code_names_it():
    """The check below, proved on made-up kinds: it finds a kind in a name, a string or an import, and it
    leaves alone a docstring, a comment and a longer word that only starts the same way."""
    made_up = {"rover", "hexapod"}
    named = [
        "if sheet.body == 'rover':\n    pass\n",
        "from wrappers.rover import driver\n",
        "import wrappers.hexapod.driver as its\n",
        "class RoverDriver:\n    pass\n",
        "def walk_the_hexapod():\n    pass\n",
        "path = 'wrappers/rover/sheet.yaml'\n",
        "speed = {'ROVER': 2}\n",
        "load(rover=True)\n",
        "message = f'the {kind} is a hexapod'\n",
    ]
    for source in named:
        assert names_a_kind(source, made_up), source
    unnamed = [
        '"""A rover is one kind of body, and a hexapod another."""\n',
        "def f():\n    'The rover does this.'\n    return 1  # as a hexapod would\n",
        "rovers_all = 1\nhexapods = 2\nhandover = 3\n",
        "if sheet.body == other.body:\n    pass\n",
    ]
    for source in unnamed:
        assert names_a_kind(source, made_up) == [], source


def test_no_code_outside_wrappers_names_a_kind_of_body():
    """Rule 5: a wrapper is one folder, and no code outside `wrappers/` knows what kind of body it runs."""
    named = kinds()
    assert named, "there is no wrapper to hold the rule against"
    found = []
    for file in code_files():
        if "wrappers" in file.relative_to(ROOT).parts[:1]:
            continue
        for line, kind in names_a_kind(file.read_text(encoding="utf-8"), named):
            found.append(f"{file.relative_to(ROOT)}:{line} names '{kind}'")
    assert found == []
