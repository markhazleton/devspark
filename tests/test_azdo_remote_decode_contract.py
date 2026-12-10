# DevSpark - (c) 2026 Make Bold Solutions. Source: https://dev.makeboldspark.com
"""Azure DevOps identity parsed from the origin remote is percent-decoded.

Remotes encode spaces (``First%20Contact``); passing the encoded name to ``az --project``
returns 404, so ``create-pr`` failed for any project whose name contains a space.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REMOTE = "https://dev.azure.com/example-org/Sample%20Project/_git/sample.repo"


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", REMOTE], check=True)
    return tmp_path


@pytest.mark.skipif(not Path("/bin/bash").exists(), reason="needs /bin/bash")
def test_bash_repo_context_decodes_remote(repo: Path):
    script = f'set -euo pipefail; . "{ROOT}/scripts/bash/common.sh"; get_azdo_repo_context'
    result = subprocess.run(
        ["/bin/bash", "-c", script], cwd=repo, capture_output=True, text=True, check=True
    )
    assert result.stdout.rstrip("\n").split("\t") == ["example-org", "Sample Project", "sample.repo"]


@pytest.mark.skipif(not shutil.which("pwsh"), reason="needs pwsh")
def test_powershell_repo_context_decodes_remote(repo: Path):
    script = (
        f". '{ROOT}/scripts/powershell/common.ps1'; $c = Get-AzdoRepoContext; "
        "\"$($c.Org)|$($c.Project)|$($c.Repo)\""
    )
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", script], cwd=repo, capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "example-org|Sample Project|sample.repo"
