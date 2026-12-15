# kura

Kura manages one declared set of coding-agent skills and portable agent bundles across the native directories of the harnesses a user selects.
The first supported harnesses are Claude Code and Pi.
Skills and agents are linked directly from a user-controlled catalog, so source edits take effect without reinstalling.
Kura is a stdlib-only Python CLI.

## Installation

Install or upgrade with Homebrew:

```sh
brew install jmanuelrosa/tap/kura
brew upgrade jmanuelrosa/tap/kura
```

Homebrew installs the command and its Python runtime, not the catalog.

For a manual install, download `kura` and `kura.sha256` from https://github.com/jmanuelrosa/kura/releases/latest.

```sh
shasum -a 256 -c kura.sha256
gh attestation verify kura --repo jmanuelrosa/kura
chmod +x kura
mv kura ~/.local/bin/
```

Installed builds report their semver with `--version`:

```sh
kura --version
```

The release tag should match that string (without the leading `v`).
The verified asset checksum still pins the exact bytes for installers and automation.

Development commands use the shim in this checkout:

```sh
./bin/kura --version
./bin/kura -h
make test
make checksum
```

## Concepts

A project is the exact current directory.
Kura never searches Git or parent directories to find one.
`$HOME` is not a project because its native harness directories are global directories.

A selected harness receives the project's complete managed skill set and selected standalone or bundled agents.
A globally enabled harness receives the complete registry-global skill and agent set after `sync` or a machine configuration change.
When a project declares a globally configured skill and its global link is missing, the selected harness receives a project-local link instead; `init` does not sync global skills.
After linking such a fallback, Kura warns which globally enabled harnesses lack the links and suggests `kura sync` as an optional way to install them globally.
Executable detection affects initialization suggestions and trust eligibility, but it never suppresses skill links.

| Harness | Project skill root | Global skill root | Project agent root | Global agent root |
|---|---|---|---|---|
| Claude Code | `.claude/skills` | `~/.claude/skills` | `.claude/agents` | `~/.claude/agents` |
| Pi | `.agents/skills` | `~/.agents/skills` | configured `pi.agents.project` | configured `pi.agents.global` |

Each skill or agent gets an independent native link.
Pi never points through Claude Code's directory.
Pi agent roots are only paths for a Markdown-compatible subagent extension to read.
Kura does not install that extension or configure it to discover the catalog directly: Kura links catalog agents into the configured Pi agent directory, which the extension must be set up to read.

## Machine configuration

Kura stores machine configuration at `${XDG_CONFIG_HOME:-~/.config}/kura/config.json`.

```json
{
  "schemaVersion": 1,
  "globalHarnesses": ["claude", "pi"],
  "pi": {
    "agents": {
      "global": "~/.pi/agent/agents",
      "project": ".pi/agents"
    }
  }
}
```

`globalHarnesses` must be sorted, unique, non-empty, and contain only `claude` or `pi`.
`pi.agents.global` and `pi.agents.project` are optional until a global or project Pi agent view is needed.
Set the paths to the agent directories your Pi subagent extension reads; Kura creates links there, not a Pi catalog setting.
The catalog path is not machine configuration and cannot be changed.

### Use catalog agents in Pi

Add standalone Markdown agents as `~/.config/kura/catalog/agents/<name>.md`.
Register each one in `agent-registry.json`, for example `{ "local": [{ "name": "architect" }] }` for `~/.config/kura/catalog/agents/architect.md`; an agent file with no registry entry is ignored.
Configure Pi's agent view paths in `config.json` as above, using the directories read by your installed Pi subagent extension.
Then run `kura config --harness pi --yes` to enable Pi as a global harness, or include `pi` when configuring global harnesses.
For project agents, run `kura init --harness pi --yes` in the project and `kura add architect --type agent`; Kura links it under the configured project agent path.
For agents with `global: true` in `agent-registry.json`, run `kura sync` to create global links under the configured global agent path.
Kura's job ends at creating those links; install/configure a Pi extension that reads that directory to make the agents available to Pi.

## Project manifest

An initialized project has `<project>/kura.json`.
The file is intended for version control.

```json
{
  "schemaVersion": 2,
  "harnesses": ["claude", "pi"],
  "skills": ["review", "tdd"],
  "agents": ["architect"],
  "bundles": ["backend"]
}
```

Only directly requested skills, standalone agents, and bundles are stored.
Dependencies are derived recursively from the current registries and bundle requirements.
Version 1 manifests are read as skill-only manifests and upgrade to version 2 when an agent or bundle selection is written after a successful project transaction.
Unsupported migrated plugins may be preserved under `legacy` and are not managed.
A malformed or newer manifest is never treated as an empty declaration.

## Catalog

Kura always reads the catalog at `~/.config/kura/catalog`.
There is no flag, environment variable, fallback, or saved setting that changes this path.
An older machine configuration's `catalog` field is ignored and removed when Kura rewrites the file.
Links to another catalog location are foreign and must be removed manually before Kura can recreate them from the fixed catalog.
The registries are the catalog: a skill, agent, or bundle exists only when `skill-registry.json`, `agent-registry.json`, or `bundle-registry.json` has an entry for it.
A missing registry file means no artifacts of that type.
Each registered name maps to its source: a skill to `skills/<name>/SKILL.md`, a standalone agent to `agents/<name>.md`, and a bundle to `bundles/<name>/`.
A source on disk with no registry entry is ignored by every command, and `doctor` notes it.
A bundle directory must contain `bundle.json`, and owns colocated `agents/*.md` and `skills/*/SKILL.md` sources.
`bundles/backend/bundle.json` may be `{}` for a self-contained bundle.
Bundle-owned agents and skills are never registry entries; registering the bundle covers them.
A registered skill or standalone agent is a global root only when its registry row sets `global` to `true`.
Omitted or `false` means it is not a global root, but required skills still install globally through dependency closure.

The registry name, the directory or file name, and the frontmatter `name` must agree.
A mismatch blocks installation.
Each registry separates `upstream` (GitHub repositories whose skills can be updated) from `local` (catalog-authored artifacts without an upstream), and `local` rows need a `name`.
`local` entries may carry descriptive groups such as `workflow` and the same global policy as upstream entries.
The old `repos` and `local_skills` keys are rejected; rename them when migrating a catalog.
Each upstream repository names the `branch` it tracks and may add a `commit`, a full 40-character SHA that `update` and `outdated` fetch instead of the branch tip, so nothing lands that the pin did not review.
Skill and agent registry entries may add:

- `groups`, descriptive tags for filtering, grouping, and recommendations
- `global`, an optional boolean declaring durable global root policy (defaults to `false`)
- `dependencies`, registered root skill names required recursively by the skill or agent
- `dependency_only`, with direct-add refusal enforced for skills
- upstream repository metadata; only skills are targets for `update` and `outdated`

Any skill, agent, or bundle row, local or upstream, may set `deprecated: true` to mark the artifact as superseded, or an object with any of `since` (an ISO date), `replaced_by` (catalog names) and `reason`, which means the same and adds the record to every warning:

```json
"deprecated": { "since": "2026-11-13", "replaced_by": ["to-specs"], "reason": "Superseded by the work bundle" }
```

A deprecated artifact stays installable: `list` marks its row and carries the flag in `--json`, `add` and `sync` warn on stderr, and `doctor` notes it while it is still in project or global views.
The flag lives on the registry row because `update` overwrites an upstream skill's files, so a marker inside them would not survive.

Editor schemas describe each registry:

- [skill-registry.schema.json](docs/schemas/skill-registry.schema.json) for `skill-registry.json`
- [agent-registry.schema.json](docs/schemas/agent-registry.schema.json) for `agent-registry.json`
- [bundle-registry.schema.json](docs/schemas/bundle-registry.schema.json) for `bundle-registry.json`
- [signals.schema.json](docs/schemas/signals.schema.json) for the optional `signals.json` that `scout` reads

Set `$schema` to the corresponding URL or a relative path for completion and validation while editing:

```json
{
  "$schema": "https://raw.githubusercontent.com/jmanuelrosa/kura/main/docs/schemas/skill-registry.schema.json",
  "version": 3,
  "local": [{ "name": "review", "global": true, "groups": ["workflow"] }]
}
```

The schemas are authoring aids rather than runtime gates.
Kura's own refusals decide whether a registry is usable, and it ignores both `$schema` and `version`.

`agent-registry.json` and `bundle-registry.json` use the same `upstream` and `local` shape, with `agents` and `bundles` respectively inside each upstream repository:

```json
{
  "$schema": "https://raw.githubusercontent.com/jmanuelrosa/kura/main/docs/schemas/bundle-registry.schema.json",
  "local": [{ "name": "backend", "groups": ["backend", "workflow"], "note": "API and data agents with their skills" }]
}
```

Agent names omit the `.md` extension; an upstream agent row with `upstream_path: "agents/architect.md"` needs `name: "architect"` to override the path basename.
Bundle rows may carry `name`, `groups`, `note`, `updated_at`, and upstream fields.
Groups are descriptive tags shared by local and upstream rows, not install policy, and are not inherited by bundle-owned artifacts.
`global`, `dependencies`, and `dependency_only` remain refused; bundle requirements belong in `bundle.json`, and bundles remain project-only.
The retired `global` group tag is refused for bundles too.
The bundle registry schema describes registry rows, not the bundle's `bundle.json` requirements or its owned source files.

### Migrating global policy

In both `skill-registry.json` and `agent-registry.json`, remove the old `global` tag from each row's `groups` and set `global` to `true`, preserving other groups and metadata.
This applies to local and upstream entries.
Kura refuses the retired tag even when the new flag is also present; there is no compatibility alias for `--group global`.
The flag must be a JSON boolean, not a string, number, or `null`.
A dependency with `global: false` or no flag can still be installed globally when a global root requires it.
Stop old Kura or provisioning mutations during the coordinated executable and catalog cutover: older Kura ignores the new flag.
Changing registry `version` does not negotiate compatibility, and Kura does not migrate registry files automatically.

Kura records neither a catalog ID nor content digests.
Matching names in different developers' catalogs are intentionally treated as equivalent intent.

## Quick start

Bootstrap the machine, once, from anywhere:

```sh
kura config --harness claude --harness pi --yes
```

Then initialize a project:

```sh
kura init --harness claude --harness pi --yes
```

Then add a project skill:

```sh
kura add review --type skill
```

Kura writes one direct entry to `kura.json`, derives dependencies, preflights every selected harness, creates all links, and writes the manifest last.
A collision in any harness prevents every write.

## Commands

Artifact commands require an explicit type where the type is meaningful.
Supported project artifact types are `skill`, `agent`, and `bundle`.
`plugin` remains parseable only to refuse with migration guidance.
`scout`, `sync`, `doctor`, `adopt`, `restore`, and `converge` take an optional `--type` that narrows a result spanning every kind.
`--type skill` and `--type agent` select every artifact of that kind, bundle members included.
`--type bundle` selects what a declared bundle contributes, which is its owned skills and agents, its requirements, and their dependency closure, plus bundle-level findings such as a missing bundle.
A refusal that concerns no single artifact, such as a native root collision or an unconfigured Pi agent path, applies to every selection.
A narrowed run never creates or deletes a link outside its selection.
If agents were previously deployed by dotfiles, Ansible, or Claude Code plugins, remove or hand off those links manually before Kura can own the same native path.

### `init`

```text
kura init [--harness {claude,pi}] [--yes] [--dry-run] [--verbose]
```

`init` is the first project mutation and refuses in `$HOME`.
It requires machine configuration to already exist and directs the user to `kura config` when it does not.
Repeated `--harness` values select the complete project harness set.
Missing global links for declared skills are filled in the project rather than requiring `sync`; conflicting global paths still refuse.
`--yes` accepts the complete safe plan.
`--dry-run` writes nothing and does not require `--yes`.
`--verbose` includes every migration and native-view decision.

Kura creates `AGENTS.md` and a minimal `CLAUDE.md` importer when neither exists.
If only `AGENTS.md` exists, it creates `CLAUDE.md` containing `@AGENTS.md`.
If only `CLAUDE.md` exists, it preserves it because Pi reads it natively.
Existing split instruction files are preserved and reported by `doctor`.
Kura never runs `git add`.

Legacy `.claude/kura.json` direct skill rows migrate into root `kura.json`.
Dependency rows are dropped and re-derived.
Agent and plugin rows are preserved under `legacy`.
The old `.agents/skills -> ../.claude/skills` topology converts only when every exposed entry is proven catalog-backed and managed.

### `config`

```text
kura config [--harness {claude,pi}] [--yes] [--dry-run] [--verbose]
```

Bare `config` prints the machine configuration and fixed catalog path.
A mutation is the first machine setup when no machine configuration exists yet: `config` is the only command that creates one, and it may create an empty `~/.config/kura/catalog/skills` after confirmation when the fixed catalog is also absent.
Once machine configuration exists, repeated `--harness` values replace the complete global harness set and immediately converge global views.
`--yes`, `--dry-run`, and `--verbose` have the same planning meanings as on `init`.

### `list`

```text
kura list --type {skill,agent,bundle} [--group [TAG]] [--json]
```

Without a project manifest, `list` shows catalog and global state and sends an initialization notice to stderr.
With a manifest, a skill is linked only when every selected native view is correct.
Human rows show each linked harness once, for example `backend (linked: claude, pi)`, and mark global installs with `(global)`.
Partial or conflicting state is `drift` and names each harness and affected bundle member without printing paths.
Link targets remain available in `--json`.
Bare `--group` groups the human report by registry group tag.
`--group TAG` filters by one opaque tag.
`--json` emits only JSON on stdout.

Existing skill row fields remain: `name`, `state`, `installed`, `global`, `groups`, `dependencies`, `reason`, `parent`, and `global_for`.
The list row's `global` reports effective policy or an actual global install, not just the registry's root flag; `global_for` attributes derived global dependencies.
Agent and bundle listings use the same state vocabulary; bundle `views` keys identify both harness and member artifact.
Agent listings show only registered root agents; bundle-owned agents appear only as member views in bundle listings.
`--group` supports `--type skill` and `--type bundle`; agent listings require ungrouped output.
The additive skill and agent `views` object is keyed by harness ID.
The `state` enumeration is `available`, `linked`, `drift`, or `missing`.

### `scout`

```text
kura scout [--type {skill,agent,bundle}] [--focus TAG] [--add] [--advise [HARNESS]]
```

`scout` requires root `kura.json` and recommends project-scoped skills, standalone agents, and bundles whose registry `groups` match the project.
Anything the project already declares or derives, and anything global, is never offered.
Without `--type`, every kind is considered and each row names its kind when more than one kind is shown.
A tag naming a technology the project uses makes a strong match; a persona or topic tag does only when it covers at least half of the tags the artifact carries that scout can observe, so generic artifacts sharing one broad tag stay in the weaker tier.
Within a tier, matches on tags few artifacts carry rank above matches on common ones.
Each bundle or agent row lists what installing it adds, its own agents included, and a skill or agent an offered bundle or agent already brings is not offered separately.
`--focus` promotes one opaque tag.
`--add` sends strong matches through the same project transaction as `add`, one transaction per kind, and stops at the first refusal.

The tags a project earns come from rules over its files: declared dependencies in `package.json`, `pyproject.toml`, `requirements*.txt`, `go.mod` and `Cargo.toml`, file names, and file contents, read to three directory levels so monorepo members count.
Kura ships default rules for the ecosystems it has always covered.
A catalog extends them with `signals.json` at its root, so a new shelf of artifacts becomes observable without a kura release:

```json
{
  "version": 1,
  "gates": ["gcp"],
  "rules": [
    {"tags": ["gcp", "infrastructure"], "files": ["cloudbuild.yaml", "app.yaml"]},
    {"tags": ["gcp"], "contains": {"files": ["*.tf"], "pattern": "provider\\s+\"google\""}},
    {"tags": ["ai"], "dependencies": {"pypi": ["anthropic", "openai"], "npm": ["@anthropic-ai/*"]}}
  ],
  "implied": {"gcp": ["devops"]}
}
```

Each rule names its `tags` and exactly one matcher: `dependencies` (ecosystem `npm`, `pypi`, `go` or `cargo` to name globs), `files` (globs, a trailing `/` for a directory, no `/` to match a name at any depth), `contains` (`files` and a regex `pattern`), or `words` (`files` and whole words, case-insensitive).
`gates` are tags an artifact is only relevant with, so they must be emitted directly by some rule; `implied` maps a direct tag to guesses, which must not be gates; `broad` tags never count as a match; `agnostic` tags are offered when nothing identifies the stack.
`focus_only` lists tags that are deliberately not observed (see `signals`).
Every list is added to the defaults, and `"defaults": false` replaces them instead.
An unreadable or invalid `signals.json` returns `DRIFT` rather than falling back.
[signals.schema.json](docs/schemas/signals.schema.json) describes the file, and [docs/signals.md](docs/signals.md) is the guide to writing signals, with recipes and troubleshooting.

`--advise` also asks an installed agent which remaining candidates fit, and prints its picks in a section of their own with the project path each one cites.
Bare `--advise` (or `--advise auto`) asks the first of the project's, then the machine's, harnesses whose executable is on `PATH`; `--advise claude` or `--advise pi` names one.
The agent runs headless with no tools, in an empty directory, and reads only what kura sends: the detected tags, the project's file paths, the first part of its README, and each candidate's name, tags and description.
That content leaves the machine through whichever model provider the harness uses.
Picks that name no candidate or cite no path inside the project are dropped, and `--add` never installs a pick.
When the agent cannot run or its answer cannot be used, the report still prints and the command returns `ADVISOR_FAILED`.

### `signals`

```text
kura signals [TAG...] [--file GLOB] [--dep ECOSYSTEM:NAME] [--contains GLOB:REGEX] [--gate] [--dry-run]
```

Bare `signals` lists the registry tags no rule observes, with the artifacts carrying them, since `scout` can never offer an artifact for a tag no project can earn.
Tags of global roots are left out, because `scout` never offers those.
Given tags and at least one matcher, it appends rules to the catalog's `signals.json`, creating it when absent:

```sh
kura signals supabase --dep 'npm:@supabase/*' --dep pypi:supabase --gate
kura signals gcp infrastructure --file cloudbuild.yaml --contains '*.tf:provider\s+"google"'
```

`--file` values form one rule and `--dep` values another, grouped by ecosystem; each `--contains` is a rule of its own, split at its first colon.
`--gate` also adds the tags to `gates`.
The whole file is validated before it is written, so a rule that would make `scout` refuse returns `USAGE` and changes nothing; an already invalid file returns `DRIFT`.
A rule already present returns `ALREADY`.
`--dry-run` prints the rules without writing.
The file is rewritten with two-space JSON indentation.
A tag no file can reveal, such as a persona, belongs under `focus_only` in `signals.json`, which tells `signals` and `doctor` the gap is deliberate; such tags are still reachable with `scout --focus`.

### `add`

```text
kura add [NAME...] --type {skill,agent,bundle} [--group TAG] [--global]
```

Project `add` requires root `kura.json`, adds direct intent, derives dependencies and bundle closures, and reconciles every selected view atomically.
`--type agent` selects standalone root agents only.
`--type bundle` selects a bundle and installs its owned agents and skills plus explicit requirements.
A fully healthy repeated add returns `ALREADY`.
A repeated add with drift repairs the selected views.
`--global` instead creates temporary scratch links in every globally enabled harness and does not write a global manifest.
The next `sync` restores registry-global policy.
`--group TAG` selects all skill or bundle members carrying that exact tag and cannot be combined with names; agent selections require explicit names.
Skill groups split by scope: without `--global`, the project half is selected; with it, the global-policy half is selected.
Bundle groups select project bundles only, store their names as direct intent, and install their full closure in one transaction.
An unknown group returns `NOT_FOUND`.
Global `add` supports skills only; typed non-skill global adds are refused.

### `remove`

```text
kura remove [NAME...] --type {skill,agent,bundle} [--group TAG] [--global] [--no-cascade]
```

Project `remove` removes direct intent, re-derives dependencies and bundle closures, and reconciles every selected view atomically.
Dependencies still required by another direct skill, agent, or bundle remain.
`--global` removes matching temporary global links from every globally enabled harness until the next `sync`.
`--group TAG` follows the same skill partition rule as `add` or removes only directly configured bundle members of the group.
A known bundle group with no directly configured members succeeds without changes; an unknown group returns `NOT_FOUND`.
`--no-cascade` remains accepted as a deprecated compatibility flag, but dependencies are declaratively derived from `kura.json`.
Global `remove` supports skills only; typed non-skill global removes are refused.

### `restore`

```text
kura restore [--type {skill,agent,bundle}] [--dry-run]
```

Bare `restore` requires root `kura.json` and creates missing direct and derived skill and agent links in every selected harness.
`--type` restores only the selected kind.
It deletes nothing.
A conflicting path refuses before any write.
A missing direct catalog skill remains declared and returns `DRIFT`.

### `converge`

```text
kura converge [--type {skill,agent,bundle}] [--all] [--root PATH] [--dry-run] [--verbose | --quiet]
```

Single-project `converge` requires root `kura.json` and reconciles every selected view.
`--type` reconciles only the selected kind and deletes only stale links inside it.
`converge --type bundle` never prunes a link no declared bundle contributes; bare `converge` remains the pruning path.
`--all` recursively scans cwd, or repeatable `--root` trees when supplied.
The scan has no depth cap, does not follow directory symlinks, prunes hidden, VCS, dependency, cache, build, and vendor trees, and recognizes only root `kura.json` files.
`--dry-run` uses the application plan without writing.
`--verbose` includes steady projects.
`--quiet` keeps stdout empty while warnings remain on stderr.

### `adopt`

```text
kura adopt [--type {skill,agent,bundle}] [--dry-run]
```

`adopt` requires root `kura.json` and considers catalog-backed links from selected harnesses.
Same-name links resolving to different targets refuse.
Inferred direct roots augment existing direct intent, derived dependencies are omitted from the manifest, and missing selected views are filled.
`--type agent` adopts root agent links into the manifest's agents.
`--type bundle` adopts a bundle only when every owned member is linked to its exact source in every selected harness.
A partially linked bundle is reported, never adopted, and the run returns `DRIFT`.
Bare `adopt` covers all three kinds, bundles first, so a skill or agent an adopted bundle already brings in is not also recorded as direct intent.
Real directories and foreign links are never adopted.

### `sync`

```text
kura sync [--type {skill,agent,bundle}] [--dry-run]
```

Bare `sync` projects the recursive registry-global skill closure and registry-global standalone agents into every globally enabled harness.
Bare `sync` also includes skill dependencies of selected global agents.
`sync --type skill` converges the same skill views as a bare `sync`, global agents' skill dependencies included, without changing agent views.
`sync --type agent` converges registry-global standalone agents without changing skill views.
`sync --type bundle` refuses with `USAGE`, because bundles are project-only.
It prunes only symlinks resolving under the fixed catalog and never touches real paths or foreign links.
If desired global state and managed state are both empty, the result succeeds.
If desired global state is empty while managed global links exist, it returns `DRIFT` and deletes nothing.
The closing report retains the exact `, 0 changes` marker used by provisioning automation.

### `update` and `outdated`

```text
kura update [NAME...] --type skill
kura outdated [NAME...] --type skill
```

These registry-wide commands act only on skills carrying upstream fields.
`local` skills are omitted unless explicitly named for an explanatory report.
They do not require project initialization.
`update` requires valid saved machine configuration because it mutates the fixed catalog.
Read-only `outdated` may inspect the fixed catalog without saved machine configuration.

### `doctor`

```text
kura doctor [--type {skill,agent,bundle}]
```

Bare `doctor` checks the catalog, machine configuration, project manifest when present, and skill, agent, and bundle views.
`--type` reports only findings about the selected kind, while machine, project, catalog-wide, instruction, executable, trust, and legacy-state findings are always shown.
It can run without a project manifest.
It returns `DRIFT` for invalid configuration or manifests, an invalid `signals.json`, missing desired content, unsafe collisions, missing required Pi agent paths, and incorrect native views.
Missing executables, trust state, split instructions, and preserved legacy rows are informational notes.
So is each catalog source with no registry entry, reported as `unregistered`: "<path> has no entry in <registry file>, so kura ignores it".
So is each deprecated artifact still in project or global views.
So is each registry tag no `scout` rule observes, unless `signals.json` lists it under `focus_only`; `kura signals` adds the rule.

### `trust`

```text
kura trust [--on | --off] [--dry-run]
```

`trust` is cwd-only and requires root `kura.json`.
It intersects selected harnesses with executables available on `PATH`, reports unavailable selected harnesses, and refuses when none are available.
`--on` and `--off` update each available selected harness.
`--dry-run` shows native targets without acquiring Pi's write lock or changing either store.

Claude Code keeps its existing Git-root and main-worktree key behavior in `~/.claude.json`.
Pi uses canonical cwd and nearest-parent semantics in `~/.pi/agent/trust.json`.
Pi trust writes follow its private proper-lockfile-compatible lock directory protocol.
A multi-harness mutation preflights every store and restores exact original bytes and modes if a later write fails.
The backend dotfiles pilot bundle is documented as the intended first migration shape, but it is not deployed yet.

## Safety and transactions

A real path or foreign symlink is never replaced or deleted.
A managed skill link must occupy the expected native path and resolve under the fixed catalog's `skills` directory or an exact declared bundle-owned skill source.
A managed agent link must occupy the expected native path and resolve under a root agent source or an exact bundle-owned agent source.

Every multi-path mutation follows one process:

1. Read and validate machine configuration, project intent, catalog metadata, and native state.
2. Derive the complete desired skill, agent, and bundle closure.
3. Build and preflight a deterministic cross-harness plan.
4. Apply filesystem changes.
5. Write configuration or manifest state last.
6. Roll back changed files and links if a later step fails.

`--yes` accepts only a safe plan and never bypasses collision checks.

## Exit codes

| Code | Name | Meaning |
|---:|---|---|
| 0 | `OK` | The operation succeeded. |
| 1 | `USAGE` | Arguments, configuration use, or an unsafe operation were invalid. |
| 2 | `NOT_FOUND` | A named skill or source was not found. |
| 3 | `DEPENDENCY_ONLY` | A dependency-only skill was named directly. |
| 4 | `WRONG_SCOPE` | Registry-global policy requires explicit global scope. |
| 5 | `ALREADY` | The requested state was already fully current. |
| 6 | `NO_PROJECT` | The command needs initialization in the exact cwd. |
| 7 | `NOT_INSTALLED` | The requested direct or global state was absent. |
| 8 | `FETCH_FAILED` | An upstream fetch failed. |
| 9 | `DRIFT` | Desired state is incomplete, invalid, conflicting, or unsafe to reconcile. |
| 10 | `ADVISOR_FAILED` | `scout --advise` printed the report but could not get usable advice. |

## Development

```sh
make test
make build
make checksum
```

Runtime code uses only the Python standard library.
Tests may use pytest and PyYAML as an oracle for the intentionally narrow frontmatter scanner.
The release zipapp is deterministic: source members are sorted and receive fixed archive timestamps.
Repository admins can start the GitHub **Release** workflow without entering a version.
The workflow calculates the next version from commits since the last stable release and leaves the default branch unchanged.
See [RELEASING.md](RELEASING.md) for the workflow and local verification checklist.
