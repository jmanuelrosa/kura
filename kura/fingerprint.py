"""What a project is made of, as group tags with the evidence for each.

`scout` reads the catalogue from the project's end. Every other command starts
from a name; this one starts from a directory and asks which tags it earns, then
offers the artifacts carrying them.

Every rule here is a heuristic over files, so a tag never travels alone: it is
paired with the evidence string that produced it, and the report prints that
verbatim. A recommendation nobody can check is one nobody should act on.

Two grades of evidence, and the difference is what splits the report in two:

    direct     something in the project says so: a declared dependency, a marker
               file, a line in a file, or the absence of one where its presence
               is the norm.
    implied    a neighbour of a direct hit. Plausible, never asserted.

The rules are data. DEFAULTS ships with kura and covers the ecosystems kura has
always read; a catalogue extends it with signals.json, because the tags are the
catalogue's vocabulary and a new shelf of artifacts (cloud, infrastructure, AI)
should not wait for a kura release to become observable. This module owns only
the evaluation: how a manifest is parsed, how a glob is walked, and the rules the
evaluation must hold (gates satisfiable from direct evidence, implications never
naming a gate), which load() refuses a catalogue for breaking.

Pure apart from reading the project directory and signals.json. Nothing here
touches the registry: tags are matched as opaque strings.
"""

import fnmatch
import json
import os
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

try:
    import tomllib
except ImportError:  # Python before 3.11: TOML manifests are simply not evidence.
    tomllib = None

SIGNALS_FILE = "signals.json"
SIGNALS_VERSION = 1

# The rules kura ships. The shape is exactly signals.json's, so one evaluator and
# one validator serve both, and a catalogue can read this as its worked example.
#
# broad    tags a large part of a catalogue carries. Matching on them ranks
#          everything as relevant, which says as much as ranking nothing.
#          `observability` is here because fourteen of fifteen seat bundles carry it
#          as boilerplate; the discriminating tag over that territory is `sentry`.
# gates    tags naming a framework, library or platform. An artifact carrying one
#          is relevant only if the project uses it, and only direct evidence
#          satisfies a gate, so every gate must be emitted directly by some rule.
# rules    each names its tags and exactly one matcher (see MATCHERS). A
#          dependency names its own technology and the platform it implies,
#          because both are facts; a DOM renderer or HTTP framework names the
#          persona it exists to serve. Bare `react` does not, since React Native
#          declares it too.
# implied  guesses from a direct hit. Values must be persona or topic tags: a gate
#          reached only by implication can never satisfy the gate.
# agnostic offered as guesses when no rule identifies the stack at all.
# focus_only (catalogue only) tags no file can reveal, such as a persona. They are
#          reached with --focus, and listing them is what tells doctor the gap is
#          deliberate rather than a rule nobody wrote yet.
DEFAULTS = {
    "broad": ["engineering", "global", "observability"],
    "gates": [
        "apollo", "astro", "database", "desktop", "electron", "expo", "fastify",
        "graphql", "hono", "ios", "mobile", "nestjs", "node", "playwright", "prisma",
        "react", "react-native", "react-router", "sentry", "swift", "tailwind",
        "tanstack", "tauri", "typescript",
    ],
    "rules": [
        {"tags": ["react"], "dependencies": {"npm": ["react"]}},
        {"tags": ["react", "frontend"], "dependencies": {"npm": ["react-dom"]}},
        {"tags": ["react-native", "mobile"], "dependencies": {"npm": ["react-native"]}},
        {"tags": ["react-router"], "dependencies": {"npm": ["react-router", "react-router-dom"]}},
        {"tags": ["expo", "mobile"], "dependencies": {"npm": ["expo", "@expo/*"]}},
        {"tags": ["astro", "frontend"], "dependencies": {"npm": ["astro"]}},
        {"tags": ["tailwind"], "dependencies": {"npm": ["tailwindcss"]}},
        {"tags": ["typescript"], "dependencies": {"npm": ["typescript"]}},
        {"tags": ["graphql"], "dependencies": {"npm": ["graphql"]}},
        {"tags": ["fastify", "node", "backend"], "dependencies": {"npm": ["fastify"]}},
        {"tags": ["hono", "node", "backend"], "dependencies": {"npm": ["hono"]}},
        {"tags": ["nestjs", "node", "backend"], "dependencies": {"npm": ["@nestjs/*"]}},
        {"tags": ["apollo", "graphql"], "dependencies": {"npm": ["@apollo/*"]}},
        {"tags": ["prisma", "database"], "dependencies": {"npm": ["prisma", "@prisma/*"]}},
        {"tags": ["playwright", "testing"], "dependencies": {"npm": ["playwright", "@playwright/*"]}},
        {"tags": ["testing"], "dependencies": {"npm": ["vitest", "jest"]}},
        {"tags": ["tanstack"], "dependencies": {"npm": ["@tanstack/*"]}},
        {"tags": ["sentry", "observability"], "dependencies": {"npm": ["@sentry/*"]}},
        {"tags": ["electron", "desktop"], "dependencies": {"npm": ["electron", "electron-builder", "@electron/*"]}},
        {"tags": ["tauri", "desktop"], "dependencies": {"npm": ["@tauri-apps/*"]}},
        # `mobile` is asserted rather than implied from swift: implying a gate is inert.
        {"tags": ["swift", "ios", "mobile"], "files": ["Package.swift", "Podfile", "*.xcodeproj/", "*.xcworkspace/"]},
        # Nothing cheaper tells a Mac app from an iPhone app. Additive on purpose,
        # since a project can ship both targets.
        {"tags": ["swift", "desktop"], "contains": {"files": ["*.xcodeproj/project.pbxproj"], "pattern": "SDKROOT = macosx"}},
        # A Tauri app is Rust-first, so package.json can be absent entirely.
        {"tags": ["tauri", "desktop"], "files": ["src-tauri/"]},
        # A coarse stand-in for reading a project's prose: whole words only, since
        # as a substring `adr` matched `loadRoutes`.
        {"tags": ["architecture"], "words": {"files": ["CLAUDE.md", "README.md"], "words": ["domain-driven", "domain model", "ddd"]}},
        {"tags": ["testing"], "words": {"files": ["CLAUDE.md", "README.md"], "words": ["tdd", "test-driven"]}},
        {"tags": ["documentation"], "words": {"files": ["CLAUDE.md", "README.md"], "words": ["adr"]}},
    ],
    "implied": {
        "react": ["frontend", "ui"],
        "react-router": ["frontend"],
        "tanstack": ["frontend"],
        "tailwind": ["frontend", "designer", "design", "ui"],
        "graphql": ["backend", "frontend"],
        "database": ["backend"],
        "electron": ["frontend", "ui"],
        "tauri": ["frontend", "ui"],
        "sentry": ["observability", "devops"],
        "playwright": ["testing"],
        "ci": ["devops"],
    },
    "agnostic": [
        "workflow", "review", "testing", "git", "planning", "productivity",
        "documentation", "refactoring",
    ],
}

TOP_KEYS = frozenset({"$schema", "version", "defaults", "broad", "gates", "rules", "implied", "agnostic", "focus_only"})
MATCHERS = ("dependencies", "files", "contains", "words")

# Evidence of absence. Real evidence, and it ranks strongly, but it says nothing
# about which ecosystem this is, so it never counts as covering the stack. Built in
# rather than data because each is a probe with its own logic, not a pattern.
GAP_TAGS = frozenset({"testing", "ci", "documentation"})
CI_MARKERS = (".github/workflows", ".gitlab-ci.yml", ".circleci", "Jenkinsfile", "bitbucket-pipelines.yml", "azure-pipelines.yml")

TEST_DIRS = ("tests", "test", "__tests__", "spec")
TEST_FILE = re.compile(r"\.(test|spec)\.[jt]sx?$|Tests?\.swift$|^test_.+\.py$|_test\.(go|py)$")
# Pruned from every walk: a dependency's own files say nothing about this project,
# and node_modules alone makes a walk unbounded.
NOISE_DIRS = frozenset({
    "node_modules", "dist", "build", "vendor", "target", ".git", ".venv", "venv",
    "__pycache__", ".next", ".turbo", ".terraform", "Pods", "DerivedData",
})
# Deep enough for a monorepo's apps/web/package.json and an infra/terraform/main.tf,
# shallow enough that a fixture tree several levels down is not read as the project.
SURVEY_DEPTH = 3
# A file a content rule reads past this is not configuration, and reading it whole
# would make a stray dump the slowest part of every run.
CONTENT_LIMIT = 1 << 20

# Dependency manifests by ecosystem: which file names to parse, and how names are
# compared. PyPI names are normalised (PEP 503) on both sides so `google_cloud-storage`
# and `google-cloud-storage` are one package.
ECOSYSTEMS = ("npm", "pypi", "go", "cargo")
RANGE_CHARS = "^~>=<! "


def _normalise(ecosystem, name):
    if ecosystem == "pypi":
        return re.sub(r"[-_.]+", "-", name).lower()
    return name


class Malformed(ValueError):
    """signals.json cannot be used. The message names what is wrong."""


@dataclass(frozen=True)
class Signals:
    broad: frozenset
    gates: frozenset
    rules: tuple
    implied: dict
    agnostic: tuple
    focus_only: frozenset = frozenset()

    @property
    def emitted(self):
        """Every tag some rule can produce as direct evidence."""
        return frozenset(tag for rule in self.rules for tag in rule["tags"]) | GAP_TAGS

    @property
    def observable(self):
        """Every tag scout can ever see. Outside it, a tag is no evidence against an artifact."""
        guessed = {tag for values in self.implied.values() for tag in values}
        return self.emitted | guessed | set(self.agnostic)


def _strings(value, where):
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item for item in value):
        raise Malformed(f"{where} must be a non-empty list of strings")
    return value


def _rule(rule, index):
    where = f"rules[{index}]"
    if not isinstance(rule, dict):
        raise Malformed(f"{where} must be an object")
    unknown = sorted(set(rule) - {"tags", *MATCHERS})
    if unknown:
        raise Malformed(f"{where} has unknown keys: {', '.join(unknown)}")
    _strings(rule.get("tags"), f"{where}.tags")
    kinds = [key for key in MATCHERS if key in rule]
    if len(kinds) != 1:
        raise Malformed(f"{where} needs exactly one of {', '.join(MATCHERS)}")
    kind = kinds[0]
    body = rule[kind]
    if kind == "dependencies":
        if not isinstance(body, dict) or not body:
            raise Malformed(f"{where}.dependencies must map an ecosystem to names")
        for ecosystem, names in body.items():
            if ecosystem not in ECOSYSTEMS:
                raise Malformed(f"{where}.dependencies has unknown ecosystem '{ecosystem}' (known: {', '.join(ECOSYSTEMS)})")
            _strings(names, f"{where}.dependencies.{ecosystem}")
    elif kind == "files":
        _strings(body, f"{where}.files")
    else:
        if not isinstance(body, dict) or set(body) != {"files", "pattern" if kind == "contains" else "words"}:
            expected = "files and pattern" if kind == "contains" else "files and words"
            raise Malformed(f"{where}.{kind} must have exactly {expected}")
        _strings(body["files"], f"{where}.{kind}.files")
        if kind == "contains":
            if not isinstance(body["pattern"], str) or not body["pattern"]:
                raise Malformed(f"{where}.contains.pattern must be a non-empty string")
            try:
                re.compile(body["pattern"])
            except re.error as exc:
                raise Malformed(f"{where}.contains.pattern is not a valid regex: {exc}") from exc
        else:
            _strings(body["words"], f"{where}.words.words")
    return rule


def _validated(data, where):
    if not isinstance(data, dict):
        raise Malformed(f"{where} must be a JSON object")
    unknown = sorted(set(data) - TOP_KEYS)
    if unknown:
        raise Malformed(f"{where} has unknown keys: {', '.join(unknown)}")
    if "version" in data and data["version"] != SIGNALS_VERSION:
        raise Malformed(f"{where} version must be {SIGNALS_VERSION}")
    if "defaults" in data and not isinstance(data["defaults"], bool):
        raise Malformed(f"{where} defaults must be a boolean")
    for key in ("broad", "gates", "agnostic", "focus_only"):
        if key in data:
            _strings(data[key], f"{where} {key}")
    rules = data.get("rules", [])
    if not isinstance(rules, list):
        raise Malformed(f"{where} rules must be a list")
    for index, rule in enumerate(rules):
        _rule(rule, index)
    implied = data.get("implied", {})
    if not isinstance(implied, dict):
        raise Malformed(f"{where} implied must map a tag to tags")
    for tag, values in implied.items():
        _strings(values, f"{where} implied.{tag}")
    return data


def _merge(base, extra):
    """Catalogue signals on top of kura's, additive throughout."""
    implied = {tag: list(values) for tag, values in base.get("implied", {}).items()}
    for tag, values in extra.get("implied", {}).items():
        implied[tag] = list(dict.fromkeys([*implied.get(tag, []), *values]))
    return {
        "broad": list(dict.fromkeys([*base.get("broad", []), *extra.get("broad", [])])),
        "gates": list(dict.fromkeys([*base.get("gates", []), *extra.get("gates", [])])),
        "rules": [*base.get("rules", []), *extra.get("rules", [])],
        "implied": implied,
        "agnostic": list(dict.fromkeys([*base.get("agnostic", []), *extra.get("agnostic", [])])),
        "focus_only": list(dict.fromkeys([*base.get("focus_only", []), *extra.get("focus_only", [])])),
    }


def build(data=None):
    """Signals from DEFAULTS, extended (or, with "defaults": false, replaced) by data.

    Refuses a set whose gates cannot all be satisfied or whose implications name a
    gate. Both fail silently otherwise: an unsatisfiable gate hides every artifact
    carrying it in every project, and an implied gate achieves nothing at all.
    """
    extra = _validated(data, SIGNALS_FILE) if data is not None else {}
    merged = _merge(DEFAULTS if extra.get("defaults", True) else {}, extra)
    signals = Signals(
        broad=frozenset(merged["broad"]),
        gates=frozenset(merged["gates"]),
        rules=tuple(merged["rules"]),
        implied=merged["implied"],
        agnostic=tuple(merged["agnostic"]),
        focus_only=frozenset(merged["focus_only"]),
    )
    unsatisfiable = sorted(signals.gates - signals.emitted)
    if unsatisfiable:
        raise Malformed(f"gates no rule emits directly: {', '.join(unsatisfiable)}")
    inert = sorted({tag for values in signals.implied.values() for tag in values} & signals.gates)
    if inert:
        raise Malformed(f"implied tags that are gates, which only direct evidence satisfies: {', '.join(inert)}")
    return signals


def unobserved(arts, signals):
    """[(tag, artifact names)] for tags scout can never see, most carried first. Pure.

    A tag outside every rule is one no project can earn, so the artifacts carrying
    only such tags never appear in a report and nothing says why. Broad and
    focus-only tags are excluded: both are declared as deliberately not evidence.
    """
    carriers = {}
    for art in arts:
        for tag in art.groups:
            carriers.setdefault(tag, []).append(art.name)
    ignored = signals.observable | signals.broad | signals.focus_only
    return sorted(
        ((tag, sorted(set(names))) for tag, names in carriers.items() if tag not in ignored),
        key=lambda pair: (-len(pair[1]), pair[0]),
    )


def signals_path(catalog_root):
    return os.path.join(str(catalog_root), SIGNALS_FILE)


def load(catalog_root):
    """The signals for this catalogue: DEFAULTS plus its signals.json when present.

    Absent is fine, since DEFAULTS alone is what every catalogue had before.
    Present and unusable refuses rather than falling back, so a typo in a rule
    cannot quietly turn into a project that matches nothing.
    """
    data = read_file(catalog_root)
    return build() if data is None else build(data)


def read_file(catalog_root):
    """signals.json as parsed JSON, or None when the catalogue has none."""
    location = None if catalog_root is None else signals_path(catalog_root)
    if location is None or not os.path.exists(location):
        return None
    try:
        with open(location, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        raise Malformed(f"{location} is not readable JSON: {exc}") from exc


# --- the project ------------------------------------------------------------


@dataclass(frozen=True)
class Survey:
    """The project's files to SURVEY_DEPTH, as sorted relative POSIX paths.

    One bounded walk serves every rule, so the cost of a run is the size of the
    tree near the root and never the number of rules. Directories end in "/".
    """

    root: object
    paths: tuple


def _dot_dirs_wanted(signals):
    """Dot-directories some rule names by path, the only ones a walk descends into."""
    wanted = set()
    for rule in signals.rules:
        for pattern in _patterns(rule):
            head = pattern.split("/", 1)[0]
            if head.startswith(".") and "/" in pattern:
                wanted.add(head)
    return wanted


def survey(project, signals=None):
    signals = signals or build()
    wanted_dots = _dot_dirs_wanted(signals)
    found = []
    root = str(project)
    for current, dirs, files in os.walk(root):
        rel = os.path.relpath(current, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirs[:] = sorted(
            d for d in dirs
            if d not in NOISE_DIRS and (not d.startswith(".") or (depth == 0 and d in wanted_dots))
        )
        prefix = "" if rel == "." else PurePosixPath(*rel.split(os.sep)).as_posix() + "/"
        found.extend(prefix + d + "/" for d in dirs)
        found.extend(prefix + f for f in files)
        if depth + 1 >= SURVEY_DEPTH:
            dirs[:] = []
    return Survey(root=project, paths=tuple(sorted(found)))


def _patterns(rule):
    if "files" in rule:
        return rule["files"]
    for kind in ("contains", "words"):
        if kind in rule:
            return rule[kind]["files"]
    return ()


def _matching(paths, pattern):
    """Paths matching a glob. Without a "/" it matches a name at any depth, as in .gitignore."""
    directory = pattern.endswith("/")
    if directory:
        pattern = pattern[:-1]
    for path in paths:
        if path.endswith("/") != directory:
            continue
        bare = path[:-1] if directory else path
        target = bare if "/" in pattern else bare.rsplit("/", 1)[-1]
        if fnmatch.fnmatchcase(target, pattern):
            yield path


def _text(project, rel):
    try:
        path = project / rel
        if path.stat().st_size > CONTENT_LIMIT:
            return None
        return path.read_text(errors="replace")
    except OSError:
        return None


def _read_json(project, rel):
    """The parsed object, or {} for anything this cannot use.

    A manifest is a mapping by definition, so valid JSON of any other shape is as
    useless as invalid JSON. A junk manifest must never turn into a traceback.
    """
    text = _text(project, rel)
    try:
        data = json.loads(text) if text is not None else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _read_toml(project, rel):
    text = _text(project, rel)
    if tomllib is None or text is None:
        return {}
    try:
        return tomllib.loads(text)
    except (tomllib.TOMLDecodeError, ValueError):
        return {}


def _table(value):
    return value if isinstance(value, dict) else {}


def _pep508(spec):
    """(name, version spec) from a PEP 508 requirement string, or None."""
    if not isinstance(spec, str):
        return None
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*([^;#]*)", spec)
    if not match:
        return None
    return match.group(1), match.group(2).strip()


def _npm(project, rel):
    data = _read_json(project, rel)
    for key in ("dependencies", "devDependencies"):
        for name, version in _table(data.get(key)).items():
            yield name, str(version)


def _pyproject(project, rel):
    data = _read_toml(project, rel)
    project_table = _table(data.get("project"))
    specs = list(project_table.get("dependencies") or [])
    for group in _table(project_table.get("optional-dependencies")).values():
        specs.extend(group if isinstance(group, list) else [])
    for group in _table(data.get("dependency-groups")).values():
        specs.extend(item for item in (group if isinstance(group, list) else []) if isinstance(item, str))
    specs.extend(_table(_table(data.get("tool")).get("uv")).get("dev-dependencies") or [])
    for spec in specs:
        parsed = _pep508(spec)
        if parsed:
            yield parsed
    poetry = _table(_table(data.get("tool")).get("poetry"))
    tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
    tables += [_table(group).get("dependencies") for group in _table(poetry.get("group")).values()]
    for table in tables:
        for name, version in _table(table).items():
            if name != "python":
                yield name, version if isinstance(version, str) else ""


def _requirements(project, rel):
    for line in (_text(project, rel) or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        parsed = _pep508(line)
        if parsed:
            yield parsed


def _gomod(project, rel):
    block = False
    for line in (_text(project, rel) or "").splitlines():
        line = line.split("//", 1)[0].strip()
        if line.startswith("require ("):
            block = True
            continue
        if block and line == ")":
            block = False
            continue
        if line.startswith("require "):
            line = line[len("require "):].strip()
        elif not block:
            continue
        parts = line.split()
        if len(parts) >= 2:
            yield parts[0], parts[1]


def _cargo(project, rel):
    data = _read_toml(project, rel)
    tables = [data.get(key) for key in ("dependencies", "dev-dependencies", "build-dependencies")]
    tables.append(_table(data.get("workspace")).get("dependencies"))
    for table in tables:
        for name, value in _table(table).items():
            version = value if isinstance(value, str) else str(_table(value).get("version") or "")
            yield name, version


# File name patterns per ecosystem, and the parser each one gets.
MANIFESTS = (
    ("npm", "package.json", _npm),
    ("pypi", "pyproject.toml", _pyproject),
    ("pypi", "requirements*.txt", _requirements),
    ("go", "go.mod", _gomod),
    ("cargo", "Cargo.toml", _cargo),
)


def declared(project, paths):
    """{ecosystem: [(name, version, manifest path)]} across every manifest surveyed.

    devDependencies and dev groups count: a project's test runner and type checker
    live there, and they are exactly the facts scout wants. Shallowest manifest
    first, so a monorepo's root speaks before its members and every run agrees.
    """
    found = {ecosystem: [] for ecosystem in ECOSYSTEMS}
    for ecosystem, pattern, parse in MANIFESTS:
        for rel in _matching(paths, pattern):
            for name, version in parse(project, rel):
                found[ecosystem].append((name, version, rel))
    def order(entry):
        name, _, rel = entry
        return (rel.count("/"), rel, name)

    return {ecosystem: sorted(entries, key=order) for ecosystem, entries in found.items()}


def has_tests(project):
    """Whether anything in the project looks like a test.

    Directory first, since that answers most projects without a walk. The walk
    stops at the first hit and prunes NOISE_DIRS and dotfiles.
    """
    if any((project / name).is_dir() for name in TEST_DIRS):
        return True
    for _, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if d not in NOISE_DIRS and not d.startswith(".")]
        if any(TEST_FILE.search(name) for name in files):
            return True
    return False


def _dependency_hits(rule, deps):
    for ecosystem, patterns in rule["dependencies"].items():
        wanted = [_normalise(ecosystem, pattern) for pattern in patterns]
        for name, version, rel in deps.get(ecosystem, ()):
            if any(fnmatch.fnmatchcase(_normalise(ecosystem, name), pattern) for pattern in wanted):
                version = version.lstrip(RANGE_CHARS)
                yield f"{name}@{version} in {rel}" if version else f"{name} in {rel}"


def _file_hits(rule, paths):
    for pattern in rule["files"]:
        for path in _matching(paths, pattern):
            yield f"{path} in the project"


def _content_hits(rule, project, paths):
    body = rule["contains"]
    regex = re.compile(body["pattern"])
    for pattern in body["files"]:
        for rel in _matching(paths, pattern):
            found = regex.search(_text(project, rel) or "")
            if found:
                yield f"{rel} contains '{found.group(0).strip()}'"


def _word_hits(rule, project, paths):
    body = rule["words"]
    for pattern in body["files"]:
        for rel in _matching(paths, pattern):
            if "/" in rel:
                continue
            text = (_text(project, rel) or "").lower()
            for word in body["words"]:
                if re.search(rf"\b{re.escape(word.lower())}\b", text):
                    yield f"{rel} mentions '{word}'"


def read(project, signals=None, surveyed=None):
    """Tags with direct evidence in the project, as {tag: evidence}.

    First evidence for a tag wins, so the reason printed is the most specific one
    found rather than the last one checked: declared dependencies, then files,
    then file contents, then absences, then prose.
    """
    signals = signals or build()
    surveyed = surveyed or survey(project, signals)
    paths = surveyed.paths
    direct = {}

    def note(tags, evidence):
        for tag in tags:
            direct.setdefault(tag, evidence)

    deps = declared(project, paths)
    for kind, hits in (
        ("dependencies", lambda rule: _dependency_hits(rule, deps)),
        ("files", lambda rule: _file_hits(rule, paths)),
        ("contains", lambda rule: _content_hits(rule, project, paths)),
    ):
        for rule in signals.rules:
            if kind in rule:
                first = next(iter(hits(rule)), None)
                if first:
                    note(rule["tags"], first)

    # Absence, which is evidence too. Each is a gap an artifact fills, so a project
    # without tests wants a testing skill more than a tested one does.
    if not has_tests(project):
        note(("testing",), "no test directory and no test files")
    if not any((project / marker).exists() for marker in CI_MARKERS):
        note(("ci",), "no CI configuration")
    if not (project / "docs").is_dir():
        note(("documentation",), "no docs/ directory")

    for rule in signals.rules:
        if "words" in rule:
            first = next(iter(_word_hits(rule, project, paths)), None)
            if first:
                note(rule["tags"], first)
    return direct


def implied(direct, signals=None):
    """Neighbours of the directly-evidenced tags, minus anything already direct.

    A tag with direct evidence is never downgraded by also being implied, which is
    why this subtracts rather than merging.
    """
    signals = signals or build()
    indirect = {}
    for tag, evidence in direct.items():
        for neighbour in signals.implied.get(tag, ()):
            if neighbour not in direct:
                indirect.setdefault(neighbour, f"implied by {tag} ({evidence})")
    return indirect


def covered(direct):
    """Whether any direct evidence identifies the stack.

    The gap tags are excluded because every project earns some of them and none
    names an ecosystem. Without that a Rust repo with no tests reads as covered.
    """
    return bool(set(direct) - GAP_TAGS)


def fallback(direct, signals=None):
    """Stack-agnostic tags to consider when no rule identifies the stack.

    Guesses rather than evidence, so the caller folds these into the implied map.
    """
    signals = signals or build()
    return {
        tag: f"no catalogue tech detected, {tag} is stack-agnostic"
        for tag in signals.agnostic
        if tag not in direct
    }
