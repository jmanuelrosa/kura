# Scout signals

This guide explains how `kura scout` decides what a project needs, and how to teach it to recognise something new.
If you only want the steps, jump to [Add a signal in five minutes](#add-a-signal-in-five-minutes).

## The idea in one paragraph

Every skill, agent and bundle in the catalog carries tags in its registry row (`groups`).
`scout` looks at the project's files, decides which tags the project *earns*, and recommends the artifacts carrying those tags.
A **signal** is a rule that says "when the project has X, it earns tag Y".
If no signal produces a tag, no project can ever earn it, and every artifact that depends on that tag is invisible to `scout`.

```text
project files ──signals──▶ tags (with evidence) ──match registry groups──▶ recommendations
```

## Where signals live

| Source | What it holds | Who edits it |
|---|---|---|
| Built into kura (`fingerprint.DEFAULTS` in `kura/fingerprint.py`) | Rules for the JavaScript, Swift and Tauri ecosystems kura has always covered | kura releases |
| `~/.config/kura/catalog/signals.json` | Your rules, for your tags | You, by hand or with `kura signals` |

The catalog file is optional.
When it exists, its rules are **added** to the built-in ones.
Tags are the catalog's vocabulary, so rules for new tags belong in the catalog, next to the registries that use them.

## Add a signal in five minutes

1. **Tag the artifact** in its registry row, for example `"groups": ["supabase"]` in `skill-registry.json`.
2. **Check whether scout can see the tag:**

   ```sh
   kura signals
   ```

   It lists every tag no rule observes, with the artifacts carrying it.
   `kura doctor` shows the same list as notes.
3. **Ask yourself: what in a project proves it uses this?** Pick the first answer that applies:

   | The project... | Use | Example |
   |---|---|---|
   | declares a package | `--dep ECOSYSTEM:NAME` | `--dep 'npm:@supabase/*'` |
   | has a file with a known name | `--file GLOB` | `--file supabase/config.toml` |
   | has a file whose *content* says so | `--contains GLOB:REGEX` | `--contains '*.tf:provider\s+"supabase"'` |
   | cannot be detected from files at all | add the tag to `focus_only` | personas like `pm`, `writing` |

4. **Preview, then add the rule:**

   ```sh
   kura signals supabase --dep 'npm:@supabase/*' --dep pypi:supabase --dry-run
   kura signals supabase --dep 'npm:@supabase/*' --dep pypi:supabase --gate
   ```

   Use `--gate` when the artifact is useless without that technology (see [Gates](#gates)).
5. **Check it worked:** run `kura signals` again (the tag is gone from the list), then `kura scout` in a project that uses the technology.
   The `Why:` line under each recommendation prints the evidence, such as `@supabase/supabase-js@2.45.0 in package.json`.

Quote any value containing `*`, as in `'npm:@supabase/*'`.
Unquoted, fish refuses the command when nothing in the current directory matches the wildcard, and other shells may expand it.

## Anatomy of signals.json

```json
{
  "$schema": "https://raw.githubusercontent.com/jmanuelrosa/kura/main/docs/schemas/signals.schema.json",
  "version": 1,
  "gates": ["gcp"],
  "rules": [
    {"tags": ["gcp", "infrastructure"], "files": ["cloudbuild.yaml", "app.yaml"]},
    {"tags": ["gcp"], "dependencies": {"pypi": ["google-cloud-*"], "npm": ["@google-cloud/*"]}},
    {"tags": ["gcp"], "contains": {"files": ["*.tf"], "pattern": "provider\\s+\"google\""}}
  ],
  "implied": {"gcp": ["devops"]},
  "focus_only": ["pm", "writing"]
}
```

Every key is optional.
The `$schema` line gives your editor completion and validation from [signals.schema.json](schemas/signals.schema.json).

| Key | Meaning | Rule of thumb |
|---|---|---|
| `rules` | Evidence that earns tags | One rule per kind of evidence |
| `gates` | Tags an artifact is useless without | Frameworks, clouds, platforms |
| `implied` | "If the project earned A, it probably also wants B" | Personas and topics only, never gates |
| `focus_only` | Tags no file can reveal | Silences the `doctor` note |
| `broad` | Tags so common they mean nothing | Rarely needed |
| `agnostic` | Guesses offered when scout recognises nothing | Rarely needed |
| `defaults` | `false` drops every built-in rule and list | Almost never |

## Rules

A rule is an object with `tags` (one or more) and **exactly one** matcher.
When the matcher finds something, the project earns every tag in `tags`.
To match on two kinds of evidence, write two rules with the same tags.

### `dependencies`: a declared package

```json
{"tags": ["ai"], "dependencies": {"pypi": ["anthropic", "openai"], "npm": ["@anthropic-ai/*", "openai"]}}
```

The key is the ecosystem, the place packages come from:

| Ecosystem | Language | Files kura reads | Name looks like |
|---|---|---|---|
| `npm` | JavaScript, TypeScript | `package.json` (`dependencies`, `devDependencies`) | `react`, `@nestjs/core` |
| `pypi` | Python (PyPI is the Python Package Index, where `pip` and `uv` install from) | `pyproject.toml` (`[project]` dependencies and optional dependencies, `[dependency-groups]`, Poetry, uv dev dependencies) and `requirements*.txt` | `boto3`, `google-cloud-storage` |
| `go` | Go | `go.mod` (`require` lines and blocks) | `cloud.google.com/go/storage` |
| `cargo` | Rust | `Cargo.toml` (`[dependencies]`, dev, build, workspace) | `aws-sdk-s3` |

Names are globs: `*` matches anything, so `@google-cloud/*` covers the whole scope and `google-cloud-*` every package with that prefix.
Matching is case-sensitive, except for `pypi`, where both sides are normalised the way pip does it: `Google_Cloud.Storage` and `google-cloud-storage` are the same package.
Reading TOML needs Python 3.11 or newer; on older Pythons `pyproject.toml` and `Cargo.toml` are silently skipped.

### `files`: a file or directory exists

```json
{"tags": ["deployment"], "files": ["Dockerfile", "wrangler.toml", "wrangler.jsonc", "fly.toml"]}
```

Any one of the globs matching is enough.
See [How globs match](#how-globs-match) for the details that trip people up.

### `contains`: a file's content matches a regex

```json
{"tags": ["aws"], "contains": {"files": ["*.tf"], "pattern": "provider\\s+\"aws\""}}
```

`pattern` is a [Python regular expression](https://docs.python.org/3/library/re.html), searched anywhere in the file.
It is case-sensitive; start it with `(?i)` to ignore case.
Files over 1 MiB are skipped.
Use it when the file name alone is ambiguous: every Terraform project has `*.tf` files, only some use the Google provider.

JSON needs every backslash doubled, so the regex `provider\s+"aws"` is written `"provider\\s+\"aws\""` in the file.
On the command line, single quotes keep it as is:

```sh
kura signals aws --contains '*.tf:provider\s+"aws"'
```

The value is split at its **first** colon, so the glob cannot contain one but the regex can.

### `words`: the project's prose mentions a word

```json
{"tags": ["architecture"], "words": {"files": ["README.md", "CLAUDE.md"], "words": ["domain-driven", "ddd"]}}
```

Whole words, case-insensitive, and only in files at the project root.
It is the weakest evidence, so it is checked last and `kura signals` has no flag for it; write it by hand.

## How globs match

Scout reads the project once, three levels deep: `apps/web/package.json` and `infra/terraform/main.tf` are seen, `a/b/c/main.tf` is not.

| Pattern | Matches | Example hits |
|---|---|---|
| no `/` | the **name**, at any depth | `Dockerfile` hits `Dockerfile` and `services/api/Dockerfile` |
| contains `/` | the **path from the project root** | `.github/workflows/*.yml` hits `.github/workflows/deploy.yml` |
| ends in `/` | a **directory** instead of a file | `src-tauri/`, `*.xcodeproj/` |

Matching is case-sensitive.
These directories are never read, because their contents are not the project: `node_modules`, `dist`, `build`, `vendor`, `target`, `.git`, `.venv`, `venv`, `__pycache__`, `.next`, `.turbo`, `.terraform`, `Pods`, `DerivedData`.
Other directories starting with a dot are skipped too, unless a rule names a path inside one at the root, like `.github/workflows/*.yml`.
Dotfiles such as `.gcloudignore` are always visible.

In a monorepo, every `package.json`, `pyproject.toml` and so on within three levels counts, and the shallowest one is quoted as evidence.

## Gates

A gate is a tag that an artifact cannot be useful without.
`react` is a gate: a React skill in a Vue project is noise, however well its other tags (`frontend`, `testing`) match.

The rule: **an artifact carrying a gate tag is only recommended if the project earned at least one of its gate tags directly.**
And a gate tag on a match makes it a strong match on its own.

Make a tag a gate when it names a framework, library, cloud or platform.
Do not make persona or topic tags (`frontend`, `testing`, `devops`) gates, or every artifact carrying them disappears from projects that do not prove them directly.

Two checks protect gates, and breaking either makes `scout` refuse with `DRIFT`:

- **Every gate must be produced directly by some rule.** A gate nothing can produce would hide its artifacts in every project forever.
- **No `implied` value may be a gate.** Gates only accept direct evidence, so implying one does nothing.

`kura signals --gate` writes the rule and the gate together, so both checks pass by construction.

## Direct, implied, and the two tiers

Each tag a project earns is either:

- **direct**: a rule found evidence. The report quotes it verbatim.
- **implied**: a neighbour of a direct tag, from `implied`. A guess, quoted as `implied by gcp (cloudbuild.yaml in the project)`.

The report has two tiers:

| Tier | When | Installed by `scout --add` |
|---|---|---|
| Strong match | a direct tag that is a gate, the `--focus` tag, or direct tags covering at least half of the artifact's observable tags | yes |
| Worth considering | anything else that matched, including every implied match | no |

Within a tier, artifacts matching rarer tags rank first.
The whole report shows at most 12 artifacts, strong ones first.

Three probes are built in and cannot be configured, because they detect an *absence*: no tests earns `testing`, no CI configuration (GitHub, GitLab, CircleCI, Jenkins, Bitbucket, Azure) earns `ci`, and no `docs/` earns `documentation`.
A project with nothing scout recognises gets the `agnostic` tags (`workflow`, `review`, `git` and similar) as guesses.

## Tags that cannot be detected

Some tags describe a person or an activity rather than a technology: `pm`, `product`, `writing`, `seo`.
No file proves a project wants them.
List them under `focus_only`:

```json
{"focus_only": ["pm", "product", "writing", "seo"]}
```

That tells `doctor` and `kura signals` the gap is on purpose, so they stop listing the tag.
The artifacts stay reachable on request:

```sh
kura scout --focus writing
```

## Recipes

Copy the command, or the rule into `rules`.

| Detect | Command |
|---|---|
| Google Cloud via Cloud Build or App Engine | `kura signals gcp infrastructure --file cloudbuild.yaml --file app.yaml --gate` |
| Google Cloud via Terraform | `kura signals gcp infrastructure --contains '*.tf:provider\s+"google(-beta)?"' --gate` |
| Google Cloud SDKs | `kura signals gcp --dep 'npm:@google-cloud/*' --dep 'pypi:google-cloud-*' --dep 'go:cloud.google.com/go*'` |
| AWS via CDK, SAM or Serverless | `kura signals aws infrastructure --file cdk.json --file samconfig.toml --file serverless.yml --gate` |
| AWS SDKs | `kura signals aws --dep 'npm:@aws-sdk/*' --dep pypi:boto3 --dep 'cargo:aws-sdk-*'` |
| Terraform, Pulumi, Helm, Kustomize | `kura signals infrastructure --file '*.tf' --file Pulumi.yaml --file Chart.yaml --file kustomization.yaml` |
| Containers and hosting | `kura signals deployment --file Dockerfile --file 'docker-compose*.yml' --file compose.yaml --file fly.toml --file vercel.json` |
| Cloudflare Workers | `kura signals cloudflare --file wrangler.toml --file wrangler.jsonc --gate` |
| LLM SDKs | `kura signals ai --dep 'npm:@anthropic-ai/*' --dep npm:openai --dep pypi:anthropic --dep pypi:openai` |
| Data tooling | `kura signals data --dep pypi:pandas --dep pypi:polars --dep pypi:dbt-core --file dbt_project.yml` |
| k6 load tests | `kura signals k6 performance --contains '*.js:from\s+[\x27"]k6' --gate` |

Each command adds one rule per kind of evidence: all `--file` values together, all `--dep` values together, and one rule for each `--contains`.

## Why is my artifact not recommended?

Work down this list; the first match is usually the answer.

1. **It is global** (`"global": true` in its row). Global artifacts are linked into every project by `kura sync`, so `scout` never offers them.
2. **It is already here**, declared in this project's `kura.json`, brought in by a declared bundle, or already linked globally. The report lists these under "Already in this project".
3. **Its tags are not observed.** Run `kura signals`; if a tag is listed, add a rule.
4. **A gate is not met.** It carries a gate tag (built-in gates include `react`, `astro`, `typescript`, `node`) the project does not prove directly. Check the evidence the rule expects actually exists within three levels.
5. **Its only matching tags are broad** (`engineering`, `global`, `observability` by default). Those never count.
6. **It was cut by the 12-artifact cap** or by `--type`. Try `kura scout --focus TAG` or `kura scout --type skill`.
7. **Its source is missing or broken.** `kura doctor` reports it.

If the rules cannot express why an artifact fits, `kura scout --advise` asks a coding agent for a second opinion; see the [README](../README.md#scout).

## When something is wrong with signals.json

| Symptom | Cause | Fix |
|---|---|---|
| `scout` exits with `DRIFT`: "Catalog signals are invalid" | The file does not parse, or breaks a rule above | The message names the key; fix it by hand |
| `gates no rule emits directly: X` | `X` is in `gates` but no rule's `tags` contains it | Add a rule for `X`, or remove it from `gates` |
| `implied tags that are gates` | An `implied` value is a gate | Remove it from `implied`; add a direct rule instead |
| `kura signals` returns `USAGE` | The rule asked for is malformed (unknown ecosystem, bad regex, missing `:`) | Nothing was written; correct the flag |
| `kura signals` returns `ALREADY` | That exact rule is already in the file | Nothing to do |

`kura signals` rewrites the file with two-space JSON indentation; hand edits are fine as long as the result is valid.
