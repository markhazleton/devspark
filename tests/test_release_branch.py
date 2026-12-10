"""Rehearse release isolation and clean ports in offline scratch repositories."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.bash_twin import BASH_EXE

ROOT = Path(__file__).resolve().parents[1]


def execute(repo: Path, *command: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if BASH_EXE:
        # Child scripts resolve a bare `bash` from PATH; on Windows that must be Git Bash, not the WSL launcher.
        env["PATH"] = str(Path(BASH_EXE).parent) + os.pathsep + env["PATH"]
    return subprocess.run(command, cwd=repo, text=True, capture_output=True, input="", timeout=30, env=env)


def git(repo: Path, *arguments: str) -> str:
    result = execute(repo, "git", *arguments)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


@pytest.fixture(params=["bash", "pwsh"])
def shell(request: pytest.FixtureRequest) -> str:
    if not shutil.which(request.param):
        pytest.skip(f"{request.param} unavailable")
    return request.param


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "test-repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Test User")
    git(root, "config", "user.email", "user@example.com")
    git(root, "config", "commit.gpgsign", "false")
    git(root, "config", "tag.gpgsign", "false")
    git(root, "remote", "add", "origin", str(tmp_path / "remote" / "test-repo"))
    (root / "app.txt").write_text("deployed\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-m", "Deployed baseline")
    git(root, "tag", "v1.0.0")
    return root


def helper(repo: Path, shell: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    if shell == "pwsh":
        return execute(repo, "pwsh", "-NoProfile", "-File",
                       str(ROOT / "scripts/powershell/release-branch.ps1"), *arguments)
    assert BASH_EXE
    return execute(repo, BASH_EXE, str(ROOT / "scripts/bash/release-branch.sh"), *arguments)


def deployment(repo: Path, tmp_path: Path, sha: str, *, second: str | None = None) -> Path:
    row = {"target": "primary", "deploymentId": 1, "releaseId": 2, "buildId": 3,
           "sourceSha": sha, "commit": sha, "status": "succeeded",
           "timestamp": "2000-01-01T00:00:00Z", "timestampField": "completedOn"}
    rows = [row]
    if second:
        rows.append({**row, "target": "secondary", "deploymentId": 4,
                     "commit": second, "sourceSha": second})
    path = tmp_path / "deployment.json"
    path.write_text(json.dumps({"repository": "test-repo", "deployments": rows}), encoding="utf-8")
    return path


def advance(repo: Path, path: str = "future.txt", text: str = "not deployed\n") -> str:
    (repo / path).write_text(text, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "One change")
    return git(repo, "rev-parse", "HEAD")


def test_cut_uses_tag_not_main_and_refuses_existing_branch(repo: Path, shell: str) -> None:
    base = git(repo, "rev-parse", "v1.0.0")
    advance(repo)
    preview = helper(repo, shell, "cut", "--tag", "v1.0.0", "--dry-run")
    assert preview.returncode == 0, preview.stderr
    assert git(repo, "branch", "--show-current") == "main"
    denied = helper(repo, shell, "cut", "--tag", "v1.0.0")
    assert denied.returncode != 0
    result = helper(repo, shell, "cut", "--tag", "v1.0.0", "--yes")
    assert result.returncode == 0, result.stderr
    assert git(repo, "rev-parse", "HEAD") == base
    assert not (repo / "future.txt").exists()
    assert helper(repo, shell, "cut", "--tag", "v1.0.0", "--yes").returncode != 0


def test_bootstrap_hotfix_and_port_keep_future_work_out(repo: Path, tmp_path: Path, shell: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    live = deployment(repo, tmp_path, base)
    future = advance(repo)
    result = helper(repo, shell, "bootstrap", "--tag", "v1.0.1",
                    "--evidence", str(live), "--yes")
    assert result.returncode == 0, result.stderr
    assert git(repo, "rev-parse", "refs/tags/v1.0.1^{commit}") == base
    result = helper(repo, shell, "hotfix-start", "--release", "release/v1.0.1",
                    "--evidence", str(live), "--name", "repair", "--scope", "app.txt", "--yes")
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)["record"]
    assert git(repo, "rev-parse", "HEAD") == base
    assert not (repo / "future.txt").exists()
    fix = advance(repo, "app.txt", "deployed plus one fix\n")
    checked = helper(repo, shell, "hotfix-check", "--record", record, "--evidence", str(live))
    assert checked.returncode == 0, checked.stderr
    git(repo, "switch", "release/v1.0.1")
    git(repo, "merge", "--ff-only", fix)
    finish = helper(repo, shell, "hotfix-finish", "--record", record, "--evidence", str(live),
                    "--source", fix, "--tag", "v1.0.2", "--yes")
    assert finish.returncode == 0, finish.stderr
    assert git(repo, "rev-parse", "main") == future
    assert git(repo, "rev-parse", "v1.0.2^{commit}") == fix
    port = helper(repo, shell, "cherry-pick", "--source", fix, "--to", "main", "--yes")
    assert port.returncode == 0, port.stderr
    assert json.loads(port.stdout)["status"] == "picked"
    assert git(repo, "rev-parse", "HEAD^") == future
    assert fix in git(repo, "log", "-1", "--format=%B")
    assert (repo / "future.txt").exists()
    repeated = helper(repo, shell, "cherry-pick", "--source", fix, "--to", "HEAD", "--yes")
    assert repeated.returncode == 0, repeated.stderr
    assert json.loads(repeated.stdout)["status"] == "already-applied"
    assert not (repo / ".archive").exists()


def test_evidence_skew_and_scope_are_not_silently_accepted(repo: Path, tmp_path: Path, shell: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    future = advance(repo)
    live = deployment(repo, tmp_path, base, second=future)
    blocked = helper(repo, shell, "bootstrap", "--tag", "v1.0.1", "--evidence", str(live), "--yes")
    assert blocked.returncode != 0
    assert "targets differ" in blocked.stderr
    result = helper(repo, shell, "bootstrap", "--tag", "v1.0.1", "--evidence", str(live),
                    "--target", "primary", "--yes")
    assert result.returncode == 0, result.stderr
    result = helper(repo, shell, "hotfix-start", "--release", "release/v1.0.1",
                    "--evidence", str(live), "--target", "primary", "--name", "repair",
                    "--scope", "app.txt", "--yes")
    assert result.returncode == 0, result.stderr
    record = json.loads(result.stdout)["record"]
    advance(repo, "unrelated.txt")
    checked = helper(repo, shell, "hotfix-check", "--record", record, "--evidence", str(live),
                     "--target", "primary")
    assert checked.returncode != 0
    assert "outside confirmed scope" in checked.stderr


def test_conflicting_pick_aborts_and_merge_commit_is_refused(repo: Path, shell: str) -> None:
    git(repo, "switch", "-c", "source")
    source = advance(repo, "app.txt", "source edit\n")
    git(repo, "switch", "main")
    target = advance(repo, "app.txt", "target edit\n")
    result = helper(repo, shell, "cherry-pick", "--source", source, "--to", "main", "--yes")
    assert result.returncode != 0
    assert "aborted" in result.stderr and "app.txt" in result.stderr
    assert git(repo, "rev-parse", "HEAD") == target
    assert git(repo, "status", "--porcelain") == ""
    git(repo, "merge", "-s", "ours", "--no-edit", "source")
    merge = git(repo, "rev-parse", "HEAD")
    result = helper(repo, shell, "cherry-pick", "--source", merge, "--to", "main", "--yes")
    assert result.returncode != 0
    assert "non-merge" in result.stderr


def test_release_branch_blocks_quickfix_and_merge_before_network(repo: Path, shell: str) -> None:
    git(repo, "switch", "-c", "release/v1.0.0")
    directory = "powershell" if shell == "pwsh" else "bash"
    extension = "ps1" if shell == "pwsh" else "sh"
    prefix = ["pwsh", "-NoProfile", "-File"] if shell == "pwsh" else [BASH_EXE]
    for script in ("quickfix-context", "merge-from-main"):
        result = execute(repo, *prefix, str(ROOT / f"scripts/{directory}/{script}.{extension}"))
        assert result.returncode != 0
        assert "hotfix" in (result.stdout + result.stderr)


def test_unrelated_tag_dirty_tree_and_unverified_evidence_are_refused(repo: Path, tmp_path: Path, shell: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-c", "candidate")
    advance(repo)
    git(repo, "tag", "v2.0.0")
    result = helper(repo, shell, "cut", "--tag", "v2.0.0", "--yes")
    assert result.returncode != 0
    assert "not on main" in result.stderr
    live = deployment(repo, tmp_path, base)
    document = json.loads(live.read_text(encoding="utf-8"))
    document["deployments"][0]["status"] = "failed"
    live.write_text(json.dumps(document), encoding="utf-8")
    result = helper(repo, shell, "bootstrap", "--tag", "v1.0.1", "--evidence", str(live), "--yes")
    assert result.returncode != 0
    assert "unsuccessful" in result.stderr
    (repo / "dirty.txt").write_text("do not discard\n", encoding="utf-8")
    result = helper(repo, shell, "cut", "--tag", "v1.0.0", "--yes")
    assert result.returncode != 0
    assert "clean worktree" in result.stderr


def test_squashed_hotfix_can_finish_without_merging_the_source_branch(repo: Path, tmp_path: Path, shell: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    live = deployment(repo, tmp_path, base)
    git(repo, "branch", "release/v1.0.0", base)
    started = helper(repo, shell, "hotfix-start", "--release", "release/v1.0.0",
                     "--evidence", str(live), "--name", "repair", "--scope", "app.txt", "--yes")
    assert started.returncode == 0, started.stderr
    metadata = json.loads(started.stdout)
    advance(repo, "app.txt", "first part\n")
    advance(repo, "app.txt", "complete repair\n")
    git(repo, "switch", "release/v1.0.0")
    git(repo, "merge", "--squash", metadata["branch"])
    git(repo, "commit", "-m", "Squashed repair")
    source = git(repo, "rev-parse", "HEAD")
    result = helper(repo, shell, "hotfix-finish", "--record", metadata["record"],
                    "--evidence", str(live), "--source", source, "--tag", "v1.0.1", "--yes")
    assert result.returncode == 0, result.stderr
    assert git(repo, "rev-parse", "v1.0.1^{commit}") == source


def test_main_contamination_and_changed_deployment_block_hotfix(repo: Path, tmp_path: Path, shell: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    live = deployment(repo, tmp_path, base)
    git(repo, "switch", "-c", "future")
    future = advance(repo)
    git(repo, "update-ref", "refs/remotes/origin/main", future)
    git(repo, "switch", "main")
    git(repo, "branch", "release/v1.0.0", base)
    started = helper(repo, shell, "hotfix-start", "--release", "release/v1.0.0",
                     "--evidence", str(live), "--name", "repair", "--scope", "app.txt",
                     "--scope", "future.txt", "--yes")
    assert started.returncode == 0, started.stderr
    record = json.loads(started.stdout)["record"]
    advance(repo, "app.txt", "repair\n")
    git(repo, "merge", "--no-edit", "origin/main")
    result = helper(repo, shell, "hotfix-check", "--record", record, "--evidence", str(live))
    assert result.returncode != 0
    assert "undeployed commits from main" in result.stderr
    deployment(repo, tmp_path, future)
    result = helper(repo, shell, "hotfix-check", "--record", record, "--evidence", str(live))
    assert result.returncode != 0
    assert "deployment changed" in result.stderr
