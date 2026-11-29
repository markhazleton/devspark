# Product Vision

> **In one sentence:** DevSpark is a playbook that makes AI coding assistants work like careful
> professional programmers: plan first, follow the team's rules, prove it works, and keep the notes
> current.
>
> **Why:** AI can write code faster than people can check it, and fast isn't the same as right.
> DevSpark keeps the speed and adds the discipline that makes the results trustworthy.

This page describes the destination: what DevSpark is for and what it will never become. The
[Roadmap](roadmap.md) describes the current path toward it, and the
[Vision and Manifesto](philosophy.md) describes the engineering beliefs behind it.

## Product purpose

AI coding agents can produce changes faster than teams can understand, verify and remember them.
DevSpark is a prompt-first toolkit of markdown prompts, templates and scripts that a team copies into
its own repository, so that the developer and any AI coding agent work from the same current truth.
It brings engineering discipline to agent-assisted delivery: planning sized to the risk, quality gates
driven by a constitution, and Knowledge that describes what the software is today. DevSpark works with
any methodology, but it depends on engineering discipline.

## Who it is for

Any software team that works with AI coding agents, from a single developer to a multi-repository
program, regardless of methodology or editor.

- Developers move from an idea to a verified change by following one predictable flow, whatever the
  size of the change.
- Tech leads get consistent, reviewable and auditable delivery across agents and contributors.
- Teams keep accurate Knowledge of the system without maintaining a history of planning documents.
- Adoption is voluntary per repository. A team takes what it needs, and a repository that does not
  adopt a change is unaffected by it.

## Defining attributes

- **Prompt-first.** There is no CLI, service, or package to install. An agent installs and upgrades
  the toolkit by following the [Quick Start](../get-started/quickstart.md).
- **Agent-neutral.** The same skills behave consistently across every supported AI agent.
- **Methodology-independent.** It fits any team process instead of prescribing one.
- **Evidence over assertion.** Gates pass on observable evidence, never on claims.
- **Temporary plans, durable truth.** Planning artifacts are disposable. Knowledge stays current.
- **Right-sized ceremony.** Process scales with the risk of the change and must earn its place.
- **Small, smart surface.** A few capable skills that infer intent, rather than many narrow ones.

## Essential capabilities

- Specify, plan and implement a change, or apply a quick fix, through the same flow.
- Review a pull request against the team's constitution.
- Release with verified current Knowledge, a generated changelog, and the completed work archived.
- Maintain a Knowledge system that detects drift between documents and code.
- Define a product Vision and discover the roadmap toward it.
- Personalize any skill for one user or the whole team without affecting others.
- Run every script in either PowerShell or Bash with the same behavior.

## What DevSpark is not

- No hosted service, runtime package, or required CLI.
- No replacement for issue tracking, boards, or CI. DevSpark creates no work items as a side effect.
- No history of past states in Knowledge. History belongs in Git and the archive.
- No mandated methodology and no organization-wide standard.

## What success looks like

- A team installs or upgrades DevSpark by following the Quick Start alone.
- Every release passes its gates using recorded evidence.
- Knowledge matches the code, and drift is detected before it misleads anyone.
- Teams adopt the skills without needing to customize them, and customize safely when they do.
- Agents follow the prompts consistently, and adherence is measured rather than assumed.
- Changes to the toolkit reach adopting teams predictably, with removals announced in advance.

## Nonnegotiable constraints

- Backward compatibility: new capabilities are additive and opt-in.
- PowerShell and Bash twins change together and behave the same.
- Tests run offline, bounded, against recorded fixtures.
- No PII or PHI in any prompt, template, test, or Knowledge document.
- The governing constitution decides any question these constraints do not answer.

## Related pages

- [Roadmap](roadmap.md)
- [Vision and Manifesto](philosophy.md)
- [About, Architecture and Controls](about.md)
