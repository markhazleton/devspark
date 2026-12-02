"""Contract tests for scripts/dependency-health.py and its Bash and PowerShell wrappers.

Every test runs offline: repositories are synthetic, and external tool output is supplied through
``--fixture`` as recorded responses shaped like real ``dotnet list package``, ``npm audit``,
``npm outdated`` and ``pip-audit`` JSON.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from tests.bash_twin import BASH_EXE, to_bash_path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "scripts" / "dependency-health.py"
HAS_PWSH = shutil.which("pwsh") is not None
HAS_BASH = BASH_EXE is not None
HAS_GIT = shutil.which("git") is not None
ALL_TOOLS = ["dotnet", "npm", "pip-audit"]


def _write(path: Path, content) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")


def _fixture(tmp_path: Path, tools=ALL_TOOLS, responses=None) -> Path:
    path = tmp_path / "fixture.json"
    _write(path, {"tools": list(tools), "responses": responses or {}})
    return path


def _run(repo: Path, *args: str, fixture: Path | None = None) -> subprocess.CompletedProcess:
    argv = [sys.executable, str(ENGINE), *args, "--repo-root", str(repo)]
    if "--detail-path" not in args:
        argv.append("--no-detail")
    if fixture is not None:
        argv += ["--fixture", str(fixture)]
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=60)


def _digest(repo: Path, *args: str, fixture: Path | None = None) -> dict:
    result = _run(repo, *args, "--json", fixture=fixture)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _approved(repo: Path, fixture: Path) -> dict:
    plan_id = _digest(repo, "plan", fixture=fixture)["plan_id"]
    return _digest(repo, "run", "--approve-plan", plan_id, fixture=fixture)


def _project(digest: dict, path: str, ecosystem: str | None = None) -> dict:
    return next(p for p in digest["projects"] if p["path"] == path and ecosystem in (None, p["ecosystem"]))


def _npm_project(repo: Path, directory: str = "web", lock: bool = True) -> None:
    _write(repo / directory / "package.json", {"name": "web", "dependencies": {"lodash": "4.17.20"}})
    if lock:
        _write(repo / directory / "package-lock.json", {
            "lockfileVersion": 3,
            "packages": {
                "": {"name": "web", "dependencies": {"lodash": "4.17.20"}},
                "node_modules/lodash": {"version": "4.17.20"},
                "node_modules/minimist": {"version": "1.2.0"},
            },
        })


def _nuget_project(repo: Path, directory: str = "api") -> None:
    _write(repo / directory / "Api.csproj",
           '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup>'
           '<PackageReference Include="Newtonsoft.Json" Version="12.0.1" /></ItemGroup></Project>')
    _write(repo / directory / "obj" / "project.assets.json", {
        "targets": {"net8.0": {
            "newtonsoft.json/12.0.1": {"type": "package"},
            "System.Text.Encodings.Web/4.5.0": {"type": "package"},
        }},
        "project": {"frameworks": {"net8.0": {"dependencies": {"Newtonsoft.Json": {}}}}},
    })


def _python_project(repo: Path, directory: str = "py") -> None:
    _write(repo / directory / "requirements.txt", "requests==2.19.0\nurllib3==1.23  # pinned\n")


def _dotnet_json(packages: list[dict], transitive: list[dict] | None = None) -> str:
    framework = {"framework": "net8.0", "topLevelPackages": packages}
    if transitive:
        framework["transitivePackages"] = transitive
    return json.dumps({"version": 1, "projects": [{"path": "api/Api.csproj", "frameworks": [framework]}]})


def _ok(stdout, returncode: int = 0) -> dict:
    return {"returncode": returncode, "stdout": stdout if isinstance(stdout, str) else json.dumps(stdout), "stderr": ""}


RECORDED = {
    "dotnet-vulnerable:api/Api.csproj": _ok(_dotnet_json(
        [{"id": "Newtonsoft.Json", "resolvedVersion": "12.0.1", "vulnerabilities": [
            {"severity": "High", "advisoryurl": "https://github.com/advisories/GHSA-5crp-9r3c-p9vr"}]}],
        [{"id": "System.Text.Encodings.Web", "resolvedVersion": "4.5.0", "vulnerabilities": [
            {"severity": "Critical", "advisoryurl": "https://github.com/advisories/GHSA-ghhp-997w-qr28"}]}],
    )),
    "dotnet-outdated:api/Api.csproj": _ok(_dotnet_json(
        [{"id": "Newtonsoft.Json", "resolvedVersion": "12.0.1", "latestVersion": "13.0.4"}])),
    "npm-vulnerable:web": _ok({"vulnerabilities": {
        "lodash": {"severity": "high", "isDirect": True, "fixAvailable": {"name": "lodash", "version": "4.18.1"},
                   "via": [{"url": "https://github.com/advisories/GHSA-35jh-r3h4-6jhm"}]},
        "minimist": {"severity": "critical", "isDirect": False, "fixAvailable": True,
                     "via": [{"url": "https://github.com/advisories/GHSA-xvch-5gv4-984h"}]},
    }}, returncode=1),
    "pip-audit-vulnerable:py": _ok({"dependencies": [
        {"name": "requests", "version": "2.19.0", "vulns": [
            {"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"]},
            {"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"]},
            {"id": "PYSEC-2023-74", "fix_versions": ["2.31.0"]}]},
        {"name": "urllib3", "version": "1.23", "vulns": []},
    ], "fixes": []}, returncode=1),
}


# --------------------------------------------------------------------------- discovery and inventory


def test_discovery_groups_workspaces_skips_excluded_dirs_and_flags_unsupported_ecosystems(tmp_path: Path) -> None:
    _write(tmp_path / "package.json", {"name": "root", "workspaces": ["packages/*"], "devDependencies": {"jest": "^29"}})
    _write(tmp_path / "packages" / "a" / "package.json", {"name": "a", "dependencies": {"left-pad": "1.3.0"}})
    _write(tmp_path / "packages" / "a" / "tools" / "package.json", {"name": "a-tools", "dependencies": {"x": "1"}})
    _write(tmp_path / "node_modules" / "dep" / "package.json", {"name": "dep", "dependencies": {"y": "1"}})
    _write(tmp_path / "bin" / "Debug" / "Copy.csproj", "<Project />")
    _nuget_project(tmp_path, "src/Api")
    _write(tmp_path / "go.mod", "module example.com/m\n")

    digest = _digest(tmp_path, "plan", fixture=_fixture(tmp_path))

    found = {(p["path"], p["ecosystem"]) for p in digest["projects"]}
    assert found == {(".", "npm"), ("packages/a/tools", "npm"), ("src/Api/Api.csproj", "nuget"), (".", "go")}
    assert _project(digest, ".", "go")["checks"]["vulnerable"]["status"] == "unsupported"
    assert digest["inventory_status"] == "inventory-incomplete"


@pytest.mark.skipif(not HAS_GIT, reason="Git required")
def test_git_discovery_honors_gitignore(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True, timeout=60)
    _write(tmp_path / ".gitignore", "vendored/\n")
    _write(tmp_path / "vendored" / "package.json", {"name": "v", "dependencies": {"z": "1"}})
    _npm_project(tmp_path)

    digest = _digest(tmp_path, "plan", fixture=_fixture(tmp_path))

    assert digest["discovery"] == "git"
    assert [p["path"] for p in digest["projects"]] == ["web"]


def test_inventory_records_direct_transitive_and_unknown_relationships(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    _nuget_project(tmp_path)
    _python_project(tmp_path)
    _write(tmp_path / "svc" / "pyproject.toml", '[project]\nname = "svc"\ndependencies = ["httpx>=0.27"]\n')
    _write(tmp_path / "svc" / "uv.lock",
           '[[package]]\nname = "svc"\nversion = "0.1.0"\nsource = { editable = "." }\n\n'
           '[[package]]\nname = "httpx"\nversion = "0.27.0"\n\n[[package]]\nname = "anyio"\nversion = "4.4.0"\n')
    detail = tmp_path / "detail.json"

    result = _run(tmp_path, "plan", "--detail-path", str(detail), fixture=_fixture(tmp_path))

    assert result.returncode == 0, result.stderr
    projects = {p["path"]: p for p in json.loads(detail.read_text(encoding="utf-8"))["projects"]}

    def relationships(path: str) -> dict:
        return {d["name"]: (d["resolved"], d["relationship"]) for d in projects[path]["dependencies"]}

    assert relationships("web") == {"lodash": ("4.17.20", "direct"), "minimist": ("1.2.0", "transitive")}
    assert relationships("api/Api.csproj") == {
        "Newtonsoft.Json": ("12.0.1", "direct"), "System.Text.Encodings.Web": ("4.5.0", "transitive")}
    assert relationships("py") == {"requests": ("2.19.0", "unknown"), "urllib3": ("1.23", "unknown")}
    assert relationships("svc") == {"anyio": ("4.4.0", "transitive"), "httpx": ("0.27.0", "direct")}


def test_unresolved_and_unsupported_inputs_are_incomplete_or_unsupported_never_clean(tmp_path: Path) -> None:
    _npm_project(tmp_path, "nolock", lock=False)
    _write(tmp_path / "oldlock" / "package.json", {"name": "o", "dependencies": {"a": "1"}})
    _write(tmp_path / "oldlock" / "package-lock.json", {"lockfileVersion": 1, "dependencies": {}})
    _write(tmp_path / "yarnapp" / "package.json", {"name": "y", "dependencies": {"a": "1"}})
    _write(tmp_path / "yarnapp" / "yarn.lock", "")
    _write(tmp_path / "norestore" / "App.csproj",
           '<Project><ItemGroup><PackageReference Include="Serilog" Version="3.0.0" /></ItemGroup></Project>')
    _write(tmp_path / "loose" / "requirements.txt", "flask>=2\n")

    digest = _digest(tmp_path, "plan", fixture=_fixture(tmp_path))

    def vulnerable(path: str) -> dict:
        return _project(digest, path)["checks"]["vulnerable"]

    assert vulnerable("nolock") == {"status": "incomplete", "reason": (
        "requires a supported lockfile; no package-lock.json; `npm install --package-lock-only` creates one")}
    assert "lockfileVersion 1" in vulnerable("oldlock")["reason"]
    assert vulnerable("yarnapp")["status"] == "unsupported"
    assert vulnerable("norestore/App.csproj")["reason"] == "requires restore; run `dotnet restore norestore/App.csproj`"
    assert vulnerable("loose")["reason"].startswith("requires pinned versions")
    assert digest["operations"] == []
    assert digest["totals"]["checks"]["clean"] == 0
    assert digest["inventory_status"] == "inventory-incomplete"


def test_repository_without_dependencies_is_distinct_from_incomplete_inventory(tmp_path: Path) -> None:
    _write(tmp_path / "README.md", "# empty\n")
    assert _digest(tmp_path, "plan", fixture=_fixture(tmp_path))["inventory_status"] == "no-dependencies-detected"

    _write(tmp_path / "web" / "package.json", {"name": "web"})
    digest = _digest(tmp_path, "plan", fixture=_fixture(tmp_path))
    assert digest["inventory_status"] == "no-dependencies-detected"
    assert _project(digest, "web")["checks"]["vulnerable"]["status"] == "not-applicable"

    _write(tmp_path / "broken" / "package.json", "{ not json")
    assert _digest(tmp_path, "plan", fixture=_fixture(tmp_path))["inventory_status"] == "inventory-incomplete"


def test_app_root_limits_discovery_and_must_stay_inside_the_repository(tmp_path: Path) -> None:
    _npm_project(tmp_path, "apps/web")
    _python_project(tmp_path)

    digest = _digest(tmp_path, "plan", "--app-root", "apps", fixture=_fixture(tmp_path))
    assert digest["scope"] == "apps"
    assert [p["path"] for p in digest["projects"]] == ["apps/web"]

    result = _run(tmp_path, "plan", "--app-root", "..", fixture=_fixture(tmp_path))
    assert result.returncode == 2
    assert "inside the repository" in result.stderr


# --------------------------------------------------------------------------- approval and checks


def test_plan_names_every_operation_and_is_stable(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    _nuget_project(tmp_path)
    _python_project(tmp_path)
    fixture = _fixture(tmp_path)

    first = _digest(tmp_path, "plan", fixture=fixture)

    assert [op["id"] for op in first["operations"]] == [
        "dotnet-vulnerable:api/Api.csproj", "dotnet-outdated:api/Api.csproj", "pip-audit-vulnerable:py",
        "npm-vulnerable:web"]
    assert all(op["destination"] and op["shares"] for op in first["operations"])
    assert _digest(tmp_path, "plan", fixture=fixture)["plan_id"] == first["plan_id"]
    assert first["fixture_mode"] is True


def test_approved_run_normalizes_merges_and_ranks_recorded_findings(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    _nuget_project(tmp_path)
    _python_project(tmp_path)

    digest = _approved(tmp_path, _fixture(tmp_path, responses=RECORDED))

    rows = [(f["id"], f["kind"], f["severity"], f["package"], f["latest"] or f["fixed"], f["direct"])
            for f in digest["findings"]]
    assert rows == [
        ("DEP1", "vulnerable", "critical", "System.Text.Encodings.Web", None, False),
        ("DEP2", "vulnerable", "critical", "minimist", "available via `npm audit fix`", False),
        ("DEP3", "vulnerable", "high", "Newtonsoft.Json", None, True),
        ("DEP4", "vulnerable", "high", "lodash", "lodash@4.18.1", True),
        ("DEP5", "vulnerable", "unknown", "requests", "2.31.0", None),
        ("DEP6", "outdated", "unknown", "Newtonsoft.Json", "13.0.4", True),
    ]
    assert digest["findings"][4]["advisory"] == "PYSEC-2018-28, PYSEC-2023-74"
    assert _project(digest, "py")["checks"]["vulnerable"] == {"status": "findings", "reason": "1 vulnerable package"}
    assert _project(digest, "web")["checks"]["outdated"]["status"] == "incomplete"


def test_missing_tools_and_declined_approval_report_incomplete(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    _nuget_project(tmp_path)
    _python_project(tmp_path)

    missing = _digest(tmp_path, "plan", fixture=_fixture(tmp_path, tools=[]))
    assert missing["operations"] == []
    assert _project(missing, "api/Api.csproj")["checks"]["vulnerable"]["reason"].startswith("dotnet not found on PATH")
    assert _project(missing, "web")["checks"]["vulnerable"]["reason"].startswith("npm not found on PATH")
    assert _project(missing, "py")["checks"]["vulnerable"]["reason"].startswith("pip-audit not found on PATH")

    declined = _digest(tmp_path, "run", "--decline", fixture=_fixture(tmp_path, responses=RECORDED))
    assert declined["findings"] == []
    assert {_project(declined, p)["checks"]["vulnerable"]["reason"] for p in ("api/Api.csproj", "web", "py")} == {
        "approval declined"}


def test_tool_failure_unreadable_output_and_partial_results_are_incomplete(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    _nuget_project(tmp_path)
    _python_project(tmp_path)
    responses = {
        "dotnet-vulnerable:api/Api.csproj": {"returncode": 1, "stdout": "",
                                             "stderr": "error: Unable to load the service index for source"},
        "dotnet-outdated:api/Api.csproj": _ok(json.dumps({"version": 1, "problems": [
            {"level": "error", "text": "No assets file was found"}]})),
        "npm-vulnerable:web": _ok("npm WARN not json"),
        "pip-audit-vulnerable:py": _ok({"dependencies": [
            {"name": "requests", "version": "2.19.0", "vulns": [{"id": "PYSEC-2018-28", "fix_versions": ["2.20.0"]}]},
            {"name": "urllib3", "skip_reason": "Dependency not found on PyPI and could not be audited"},
        ]}, returncode=1),
    }

    digest = _approved(tmp_path, _fixture(tmp_path, responses=responses))

    api = _project(digest, "api/Api.csproj")["checks"]
    assert api["vulnerable"]["reason"] == "dotnet exited 1: error: Unable to load the service index for source"
    assert api["outdated"]["reason"] == "dotnet reported: No assets file was found"
    assert _project(digest, "web")["checks"]["vulnerable"]["reason"] == "npm returned unreadable output"
    assert _project(digest, "py")["checks"]["vulnerable"] == {
        "status": "incomplete", "reason": "partial result: 1 package could not be checked"}
    assert [f["package"] for f in digest["findings"]] == ["requests"]
    assert digest["totals"]["checks"]["clean"] == 0


def test_run_refuses_an_approval_for_a_different_plan(tmp_path: Path) -> None:
    _npm_project(tmp_path)

    result = _run(tmp_path, "run", "--approve-plan", "000000000000", "--json",
                  fixture=_fixture(tmp_path, responses=RECORDED))

    assert result.returncode == 2
    assert result.stdout == ""
    assert "plan changed since approval" in result.stderr


# --------------------------------------------------------------------------- output


def test_digest_is_bounded_and_points_to_the_detail_file(tmp_path: Path) -> None:
    for index in range(55):
        _write(tmp_path / f"p{index:02}" / "package.json", {"name": f"p{index}", "dependencies": {"a": "1"}})
    _npm_project(tmp_path)
    vulnerabilities = {f"pkg{i:02}": {"severity": "low", "isDirect": False, "via": [{"url": f"https://example.test/{i}"}]}
                       for i in range(12)}
    fixture = _fixture(tmp_path, responses={"npm-vulnerable:web": _ok({"vulnerabilities": vulnerabilities}, 1)})
    detail = tmp_path / "out" / "detail.json"
    plan_id = _digest(tmp_path, "plan", fixture=fixture)["plan_id"]

    result = _run(tmp_path, "run", "--approve-plan", plan_id, "--json", "--detail-path", str(detail), fixture=fixture)

    digest = json.loads(result.stdout)
    assert (len(digest["projects"]), digest["projects_omitted"]) == (50, 6)
    assert (len(digest["findings"]), digest["findings_omitted"]) == (10, 2)
    assert digest["detail_path"] == "out/detail.json"
    stored = json.loads(detail.read_text(encoding="utf-8"))
    assert (len(stored["projects"]), len(stored["findings"])) == (56, 12)


def test_markdown_section_ends_before_the_finding_candidates(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    fixture = _fixture(tmp_path, responses=RECORDED)
    plan = _run(tmp_path, "plan", fixture=fixture).stdout
    plan_id = _digest(tmp_path, "plan", fixture=fixture)["plan_id"]
    assert f"run --approve-plan {plan_id}" in plan
    assert "`npm audit --json --package-lock-only`" in plan

    report = _run(tmp_path, "run", "--approve-plan", plan_id, fixture=fixture).stdout

    section, marker, candidates = report.partition("<!-- end of dependency report section -->")
    assert marker
    assert section.startswith("## Package/Dependency Analysis")
    assert "| `web` | npm | 2 | resolved (package-lock.json) | findings: 2 vulnerable packages |" in section
    assert "lodash" not in section
    assert "| DEP2 | vulnerable | high | `web` | lodash |" in candidates


# --------------------------------------------------------------------------- wrappers


def _wrapper_output(argv: list[str]) -> dict:
    result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(not (HAS_PWSH and HAS_BASH), reason="PowerShell and Bash required")
def test_bash_and_powershell_wrappers_emit_identical_digests(tmp_path: Path) -> None:
    _npm_project(tmp_path)
    _nuget_project(tmp_path)
    _python_project(tmp_path)
    fixture = _fixture(tmp_path, responses=RECORDED)
    plan_id = _digest(tmp_path, "plan", fixture=fixture)["plan_id"]
    args = ["run", "--approve-plan", plan_id, "--json", "--no-detail"]

    pwsh = _wrapper_output(["pwsh", "-NoProfile", "-File", str(ROOT / "scripts/powershell/dependency-health.ps1"),
                            *args, "--repo-root", str(tmp_path), "--fixture", str(fixture)])
    bash = _wrapper_output([BASH_EXE, to_bash_path(ROOT / "scripts/bash/dependency-health.sh"),
                            *args, "--repo-root", to_bash_path(tmp_path), "--fixture", to_bash_path(fixture)])

    assert pwsh == bash
    assert pwsh == _digest(tmp_path, "run", "--approve-plan", plan_id, fixture=fixture)
