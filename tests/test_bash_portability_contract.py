# DevSpark - (c) 2026 Make Bold Solutions. Source: https://dev.makeboldspark.com
"""Shipped bash scripts must run on macOS: /bin/bash 3.2 with BSD sed and grep.

Bash 4 builtins fail outright on 3.2, and GNU-only regex escapes (\\s, \\S, \\b, \\+) make BSD
sed and grep silently match nothing, so both are rejected statically here.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import bash_twin

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = sorted((ROOT / "scripts" / "bash").glob("*.sh")) + sorted(
    (ROOT / "eng").rglob("*.sh")
)

FORBIDDEN = {
    "mapfile/readarray (bash 4)": re.compile(r"\b(mapfile|readarray)\b"),
    "associative array (bash 4)": re.compile(r"\b(declare|local|typeset)\s+-[a-zA-Z]*A"),
    "case modification ${v^} ${v,} (bash 4)": re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*(\^|,)"),
    "grep -P (not in BSD grep)": re.compile(r"\bgrep\s+(-[a-zA-Z]*P|--perl-regexp)"),
    "GNU regex escape in sed/grep (BSD ignores it)": re.compile(
        r"\b(sed|grep)\b[^|;]*'[^']*(\\[sSbw]|\\\+)[^']*'"
    ),
}


def _code_lines(path: Path):
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.lstrip().startswith("#"):
            yield number, line


def test_scripts_are_discovered():
    assert len(SCRIPTS) > 20


def test_git_bash_is_discovered_next_to_git_on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    git_dir = tmp_path / "custom-git" / "cmd"
    bash = git_dir.parent / "bin" / "bash.exe"
    bash.parent.mkdir(parents=True)
    bash.touch()
    monkeypatch.setattr(bash_twin.shutil, "which", lambda name: str(git_dir / "git.exe"))

    assert bash_twin._find_git_bash() == bash


def test_git_bash_falls_back_to_program_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(bash_twin.shutil, "which", lambda name: None)
    monkeypatch.setenv("ProgramFiles", str(tmp_path))

    assert bash_twin._find_git_bash() == tmp_path / "Git" / "bin" / "bash.exe"


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_bash4_or_gnu_only_constructs(path: Path):
    hits = [
        f"{path.relative_to(ROOT)}:{number}: {label}: {line.strip()}"
        for number, line in _code_lines(path)
        for label, pattern in FORBIDDEN.items()
        if pattern.search(line)
    ]
    assert not hits, "\n".join(hits)


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_unguarded_array_expansion(path: Path):
    """Under set -u, bash 3.2 treats "${a[@]}" of an empty array as unbound; use ${a[@]+"${a[@]}"}."""
    unguarded = re.compile(r'(?<![+-])"\$\{[A-Za-z_][A-Za-z0-9_]*\[[@*]\]\}"')
    hits = [
        f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
        for number, line in _code_lines(path)
        for match in unguarded.finditer(line)
        if not line[: match.start()].endswith('[@]+')
    ]
    assert not hits, "\n".join(hits)


@pytest.mark.skipif(not Path("/bin/bash").exists(), reason="needs /bin/bash")
@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_parses_under_system_bash(path: Path):
    result = subprocess.run(["/bin/bash", "-n", str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("sed"), reason="needs a POSIX sed (macOS/Linux)")
@pytest.mark.parametrize(
    ("script", "text", "expected"),
    [
        ("s/-+/-/g", "feature--x---y", "feature-x-y"),
        ("s/[A-Za-z0-9_-]{40,}/[redacted]/g", "key " + "a" * 45 + " end", "key [redacted] end"),
        ("s/^###[[:space:]]*//", "###   Heading", "Heading"),
    ],
)
def test_portable_sed_patterns_match(script: str, text: str, expected: str):
    result = subprocess.run(["sed", "-E", script], input=text, capture_output=True, text=True)
    assert result.stdout.strip() == expected
