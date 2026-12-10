# Dependency health in site audit

**Status**: Complete

## Intended outcome

Extend the existing full and packages-scope site audits to discover dependency
inputs across the selected repository or application and report dependency
health for mixed NuGet, npm, and Python projects. The existing site-audit
command remains the entry point; no new command is required.

Discovery, inventory, check execution and output normalization run in a
script. The agent consumes a bounded digest and never reads manifests,
lockfiles or raw tool output to produce the dependency section.

## Current state

Basis: commit `5ef5eb3`.

- Each pre-scan reports at most one package manager, and the twins disagree:
  - Bash takes the first root-level match in the order `pyproject.toml`,
    `requirements.txt`, `package.json`, `go.mod`, `Cargo.toml` and never
    detects .NET (`scripts/bash/site-audit.sh:100`).
  - PowerShell checks the same root files but keeps the last match, and any
    `*.csproj` anywhere in the tree overwrites all of them
    (`scripts/powershell/site-audit.ps1:224`, `:312`).
  - Only the PowerShell .NET probe recurses; every other probe is root-only,
    so nested projects are missed.
- PowerShell runs `pip-audit` unconditionally whenever `pyproject.toml`
  exists (`scripts/powershell/site-audit.ps1:243`). That is a network call
  without approval, and it audits the active interpreter environment rather
  than the project's declared dependencies. Bash has no equivalent.
- The command tells the agent to read manifests and run `pip-audit`,
  `npm audit` and similar tools itself (`templates/commands/site-audit.md:286`),
  so raw manifests and tool output enter agent context.
- The report is capped at "Max findings in report: 5"
  (`templates/commands/site-audit.md:74`), and its template has a single
  `### Package Manager:` section (`templates/commands/site-audit.md:557`).
- Bash pre-scan exclusions: `node_modules`, `.git`, `venv`, `.venv`,
  `__pycache__`, `dist`, `build`, `.next`, `coverage`, `.devspark.work`,
  `.archive` (`scripts/bash/site-audit.sh:73`).
- `tests/test_site_audit_scope_contract.py` covers scope acceptance and
  knowledge-field parity only; nothing covers packages. The prompt snapshot
  is `tests/fixtures/snapshot-baseline/command-bodies.json`.

## Acceptance evidence

- **Discovery.** Both scopes find supported manifests and lockfiles at any
  depth inside the selected repository or application and group them into
  projects: an npm root with its workspace members, a .NET project with its
  `Directory.Packages.props` and lockfile, a Python project with its lock.
  Excluded directories are skipped. Every detected ecosystem appears; multiple
  ecosystems and projects are never collapsed into one manager. Detected but
  unsupported formats are listed with status `unsupported`.
- **Inventory.** Each dependency records its declared requirement. Resolved
  version and direct/transitive classification appear only when a lockfile or
  an existing assets file provides them; otherwise the entry is `unresolved`.
  No version or relationship is invented.
- **Checks.** `outdated` and `vulnerable` are separate checks per project.
  Findings carry project path, package, current version, latest or fixed
  version when the tool reports it, and advisory id and severity for
  vulnerabilities.
- **Status vocabulary.** Every check reports exactly one of `clean`,
  `findings`, `incomplete: <reason>`, `unsupported`, `not-applicable`. A
  missing tool, lockfile, assets file, credential or network, declined
  approval, unsupported format, tool failure or partial output yields
  `incomplete` with an actionable reason, never `clean`. At repository level,
  `no-dependencies-detected` is distinct from `inventory-incomplete`.
- **Report.** A coverage table (project × check × status) and inventory totals
  always appear, outside the 5-finding cap. Dependency findings compete for
  the cap like any other finding, and the report states how many dependency
  findings the cap omitted.
- **Compatibility.** Every documented scope still runs. Existing pre-scan
  `packages` keys stay present; the multi-project result is added under a new
  key.
- **Safety.** The audit never modifies manifests or lockfiles, installs
  tools, restores or updates packages. Its only writes are the audit report
  and the dependency detail file under `.devspark.work/audit/`. Before any
  network check, the offline plan lists each operation, its destination and
  the data it sends; the agent shows that list and asks once. Pending checks
  report `incomplete: not approved`; declined checks report
  `incomplete: approval declined`.
- **Tests.** Offline synthetic fixtures cover mixed and nested projects,
  workspace grouping, exclusions, inventory with and without lockfiles,
  recorded tool output producing findings, a missing tool, declined approval,
  tool failure, the `no-dependencies-detected` versus `inventory-incomplete`
  distinction, and identical output from the PowerShell and Bash entry points.
  Tool invocations are replaced with recorded output; no test contacts a
  registry or uses credentials, and every subprocess has a timeout.
- **Token bound.** For the dependency section the agent reads only the digest.
  Digest size is bounded independently of repository size: row lists are
  capped and totals are always present.

## Script-first design

Follow the existing pattern of one Python engine with thin twin wrappers
(`scripts/judge.py` with `scripts/bash/judge.sh` and
`scripts/powershell/judge.ps1`; `scripts/knowledge-integrity.py`), and the
script-first precedents in `.knowledge/governance/devspark-prompt-mapping.md:274`
and `templates/commands/merge-from-main.md:20`.

1. **One engine.** `scripts/dependency-health.py`, using the Python 3.11
   standard library (`tomllib`, `json`, `xml.etree`), with
   `scripts/bash/dependency-health.sh` and
   `scripts/powershell/dependency-health.ps1` wrappers. Both site-audit
   pre-scans call it instead of re-implementing detection, so parity holds by
   construction, and the unapproved `pip-audit` call is removed.
2. **Plan, then run.** `plan` (offline) emits the inventory, the offline
   coverage and the proposed external operations with destination and data
   shared, under a plan id. `run --approve-plan <id>` executes exactly that
   plan and refuses (exit 2) if the plan changed since approval;
   `run --decline` executes nothing. The agent never composes tool command
   lines.
3. **Normalization in the script.** The engine parses tool JSON
   (`npm audit`, `dotnet list package --format json`, `pip-audit`) into the
   status vocabulary; raw output never reaches the agent.
4. **Two outputs.** A compact digest on stdout (coverage table, totals, the
   top findings ranked by severity with stable ids `DEP1`…) and full detail
   at `.devspark.work/audit/YYYY-MM-DD_dependencies.json`. The agent opens the
   detail file only to answer a question about a specific package.
5. **Pre-rendered section.** The engine renders the report's dependency
   section as Markdown and the agent inserts it unchanged, the same way PR
   Review consumes `pr-risk.py` tables instead of reconstructing them.
6. **Smaller prompt.** Section 7 of `templates/commands/site-audit.md`
   shrinks to: run the plan, request approval, run approved checks, consume
   the digest. Its tool instructions and the dependency subsections of the
   report template are replaced. `--scope=packages` gains a token-budget note:
   do not read manifests or lockfiles, or re-run checks the digest reports.
7. **Degradation.** Without Python 3.11+, every dependency check reports
   `incomplete: Python 3.11+ unavailable` and the rest of the audit continues.

Out of scope: porting the rest of the pre-scan (file counts, secret and TODO
scans) to the engine, although the same twin drift exists there.

## Material Decisions

- Dependency health extends `--scope=packages` and is part of `--scope=full`;
  no new command. Remediation is a separate, explicitly approved
  implementation action. — Basis: `templates/commands/site-audit.md` @ 5ef5eb3
- Implement in public DevSpark only. BSW.DevSpark portability is decided
  separately, and that repository is unchanged by this work. — Basis:
  developer direction; `templates/commands/site-audit.md` @ 5ef5eb3
- NuGet, npm and Python are the first supported ecosystems. Other
  package-manager formats are discovered and reported `unsupported`. —
  Basis: `templates/commands/site-audit.md` @ 5ef5eb3
- Preserve the constitution requirement, application scoping and report
  location `.devspark.work/audit/YYYY-MM-DD_results.md`. — Basis:
  `templates/commands/site-audit.md` @ 5ef5eb3
- Checks use native tools in modes that need no install or restore, as listed
  in the check tool matrix below. Querying OSV.dev and public registries
  directly is rejected because it ignores private feeds and credentials and
  risks false `clean` results. — Basis: `templates/commands/site-audit.md`,
  `scripts/powershell/site-audit.ps1` @ 5ef5eb3
- The audit never restores packages. A check that needs a restore reports
  `incomplete: requires restore` and names the command the developer can run.
  — Basis: `templates/commands/site-audit.md` @ 5ef5eb3
- `yarn.lock` and `pnpm-lock.yaml` are detected, but their resolution and
  checks report `unsupported` in the first version. — Basis:
  `scripts/powershell/site-audit.ps1` @ 5ef5eb3
- Discovery uses `git ls-files --cached --others --exclude-standard` plus the
  fixed exclusion list, falling back to a directory walk outside Git.
  Fixture and example projects are not heuristically skipped; an
  application-scoped audit limits discovery to the application root. — Basis:
  `scripts/bash/site-audit.sh`, `.knowledge/governance/constitution.md` @ 5ef5eb3
- One approval per audit run covers every operation the plan lists; there are
  no per-tool prompts. — Basis: `templates/commands/site-audit.md` @ 5ef5eb3
- Unused and missing dependency detection stays in `--scope=unused`, outside
  dependency health. — Basis: `templates/commands/site-audit.md` @ 5ef5eb3
- The digest lists at most 50 project rows and 10 findings; totals and the
  count of omitted rows are always present. — Basis:
  `templates/commands/site-audit.md` @ 5ef5eb3
- `inventory-complete` requires every project with dependencies to be
  resolved without errors; an unresolved or unsupported lockfile, an
  unreadable manifest or an unsupported ecosystem makes the repository
  `inventory-incomplete`. — Basis: `scripts/dependency-health.py`
- Vulnerabilities merge to one finding per project, package and version, with
  the worst severity, every advisory and the highest fix version, so one
  package cannot crowd the 10-finding digest. — Basis:
  `scripts/dependency-health.py`

### Check tool matrix

| Ecosystem | Inventory and resolution (offline) | Vulnerable | Outdated |
|---|---|---|---|
| NuGet | `*.csproj` `PackageReference`, `Directory.Packages.props`, `packages.config`; resolved from `packages.lock.json` or an existing `obj/project.assets.json` | `dotnet list package --vulnerable --include-transitive --format json`, only when assets already exist | `dotnet list package --outdated --format json`, same condition |
| npm | `package.json` with workspaces; resolved from `package-lock.json` v2+ | `npm audit --json --package-lock-only` | `npm outdated --json` only when `node_modules` exists; otherwise `incomplete` |
| Python | `pyproject.toml` (PEP 621 and Poetry), `requirements*.txt`; resolved from `poetry.lock`, `uv.lock` or fully pinned requirements | `pip-audit -r <pinned> --no-deps --disable-pip --format json`; the engine converts locks to a temporary pinned list | `incomplete: no non-installing tool` in the first version |

## Required Obligations

- [x] PowerShell and Bash entry points produce the same dependency digest for the same repository — Authority: Constitution VI Platform Parity — Evidence: `tests/test_dependency_health_contract.py` (`test_bash_and_powershell_wrappers_emit_identical_digests`), `tests/test_site_audit_scope_contract.py` (`test_both_twins_report_the_same_dependency_plan`); byte-identical wrapper output and the same plan id from both pre-scans in the 2026-12-10 manual run
- [x] Tests run offline on recorded fixtures with bounded subprocess timeouts and no registry or credential use — Authority: Constitution IX Verification Command Discipline — Evidence: every engine subprocess passes `timeout=` (`scripts/dependency-health.py:80`, `:96`, `:745`); tool calls are replaced by `--fixture` recordings in `tests/test_dependency_health_contract.py`
- [x] Existing scopes and existing pre-scan `packages` keys keep working; new output is additive — Authority: Constitution I Backward Compatibility — Evidence: `tests/test_site_audit_scope_contract.py` (`test_documented_scopes_are_discovered` and both `accepts_every_documented_scope` tests); both pre-scans emit `packages` plus the new `dependency_health` key
- [x] The engine uses only the Python 3.11 standard library and PyYAML — Authority: Constitution Additional Constraints — Evidence: `scripts/dependency-health.py:18-38` imports only standard-library modules
- [x] Changed Markdown passes `npx markdownlint-cli2` — Authority: Constitution VIII Markdown Quality — Evidence: 0 errors on `templates/commands/site-audit.md` and `.knowledge/governance/devspark-prompt-mapping.md` (2026-12-10)
- [x] Knowledge describing site-audit behavior is updated in the same change — Authority: Constitution X Knowledge Currency — Evidence: `.knowledge/governance/devspark-prompt-mapping.md` updated in 721796e; no other `.knowledge/` file describes site-audit; `build_knowledge_index.py --check` exits 0

## Next action

1. Done (0a051e9): `scripts/dependency-health.py`, its wrappers and
   `tests/test_dependency_health_contract.py` (14 offline tests, including
   twin parity). The `dotnet list package`, `npm audit` and `pip-audit` JSON
   shapes the fixtures use were confirmed against the real tools.
2. Done (0a051e9): both site-audit pre-scans call the engine; the unapproved
   `pip-audit` call is removed; `tests/test_site_audit_scope_contract.py`
   covers dependency-plan parity and the absence of unapproved audit tools.
3. Done (721796e): section 7 and the dependency report template in
   `templates/commands/site-audit.md` are rewritten, and
   `.knowledge/governance/devspark-prompt-mapping.md` is updated. Deviation:
   the snapshot delta is recorded as a `site-audit` entry in `NAMED_DELTAS`
   (`tests/test_snapshot_neutral_contract.py`) instead of by editing
   `tests/fixtures/snapshot-baseline/command-bodies.json`, which stays the
   pre-change reference.
4. Manual end-to-end run, 2026-12-10, on a synthetic mixed repository (npm
   workspace with `package-lock.json` v3, a .NET project without assets,
   pinned Python requirements, a root `go.mod`, an ignored `node_modules`):
   - Done, offline plan: 4 projects, `inventory-incomplete`; `node_modules`
     skipped; the workspace member grouped under `web`; go `unsupported`;
     NuGet `incomplete: requires restore` naming `dotnet restore`; missing
     `pip-audit` reported `incomplete` with an install hint; one operation
     (`npm audit --package-lock-only`) listed with destination and data shared.
   - Done, declined: `run --decline` reports `incomplete: approval declined`
     and executes nothing; a wrong plan id exits 2; the repository is
     unmodified.
   - Done, parity: Bash and PowerShell wrappers emit byte-identical digests,
     and both site-audit pre-scans report the same plan id with `packages`
     still present.
   - Done, approved (developer approval granted 2026-12-10):
     `run --approve-plan e0f7d5fbe80c` ran only the planned `npm audit`;
     `web` reported `findings: 2 vulnerable packages`, ranked DEP1 minimist
     1.2.5 (critical, fixed 1.2.8) and DEP2 lodash 4.17.20 (high, four
     advisories merged into one finding, fixed 4.18.1); the other checks kept
     their `incomplete` or `unsupported` status; the Markdown section ended
     at the end marker before the finding candidates; the detail file was
     written; the repository is unmodified.

Full suite, 2026-12-10: 2572 passed, 4 skipped, 1 failed. The failure,
`tests/test_address_pr_review_contract.py::test_both_shells_agree_on_native_legacy_interpretation`
(em-dash garbled on the Bash side under Windows), also fails on `origin/main`
and is outside this change.
