"""`kura signals`: which catalogue tags scout can observe, and adding a rule that observes one.

A tag no rule can produce is one no project ever earns, so every artifact carrying
only such tags is invisible to `scout` and nothing says why. Bare, this lists those
tags. Given tags and a matcher, it appends the rule to the catalogue's signals.json,
which is the one place the mapping lives (ADR 0009), so adding a tag to a registry
and teaching scout to see it stay one edit apart.

The file is validated as a whole before it is written, with the same checks scout
applies when it loads it, so this command cannot leave a signals.json that makes
scout refuse.
"""

import json
from pathlib import Path

from .. import catalog as cat
from .. import checks, errors, fingerprint, scope, ui
from ..transaction import Action, Failed, apply, snapshot
from . import common

HINT = "kura signals TAG --file GLOB  (or --dep ECOSYSTEM:NAME, --contains GLOB:REGEX)"
EXAMPLES_SHOWN = 3


def offerable(catalog):
    """Artifacts scout could ever offer: global roots are never offered, so their tags do not count."""
    effective = scope.global_set(catalog)
    return [
        art
        for kind in (cat.SKILL, cat.AGENT, cat.BUNDLE)
        for art in cat.visible(catalog, kind)
        if kind == cat.BUNDLE or not scope.belongs_global(art, effective)
    ]


def findings(catalog, signals):
    """doctor's notes, one per tag no rule observes."""
    return [
        checks.Finding(
            "unobserved-tag",
            checks.NOTE,
            f"tag '{tag}'",
            f"carried by {ui.names_or_count(names, 'artifact', EXAMPLES_SHOWN)}, but no scout signal observes it; "
            f"add a rule with `kura signals {tag} --file GLOB`, or list it under focus_only in signals.json",
            None,
        )
        for tag, names in fingerprint.unobserved(offerable(catalog), signals)
    ]


def _split(value, flag):
    head, sep, tail = value.partition(":")
    if not sep or not head or not tail:
        raise common.Refusal(errors.USAGE, f"{flag} takes LEFT:RIGHT, got '{value}'.")
    return head, tail


def rules_from(tags, files=(), deps=(), contains=()):
    """The rules one invocation asks for: files and dependencies grouped, each --contains its own."""
    rules = []
    if files:
        rules.append({"tags": list(tags), "files": list(dict.fromkeys(files))})
    if deps:
        by_ecosystem = {}
        for value in deps:
            ecosystem, name = _split(value, "--dep")
            by_ecosystem.setdefault(ecosystem, [])
            if name not in by_ecosystem[ecosystem]:
                by_ecosystem[ecosystem].append(name)
        rules.append({"tags": list(tags), "dependencies": by_ecosystem})
    for value in contains:
        glob, pattern = _split(value, "--contains")
        rules.append({"tags": list(tags), "contains": {"files": [glob], "pattern": pattern}})
    return rules


def extended(data, rules, gates):
    """(new signals.json data, rules added, gates added). Pure."""
    base = dict(data) if isinstance(data, dict) else {"version": fingerprint.SIGNALS_VERSION}
    existing = list(base.get("rules") or [])
    added = [rule for rule in rules if rule not in existing]
    current_gates = list(base.get("gates") or [])
    known_gates = set(current_gates) | (set(fingerprint.DEFAULTS["gates"]) if base.get("defaults", True) else set())
    new_gates = [tag for tag in dict.fromkeys(gates) if tag not in known_gates]
    if added:
        base["rules"] = existing + added
    if new_gates:
        base["gates"] = current_gates + new_gates
    return base, added, new_gates


def _show(root):
    catalog = common.loaded_catalog(root)
    data = _current(root)
    signals = fingerprint.build(data)
    from_catalog = len((data or {}).get("rules") or [])
    location = ui.path(Path(fingerprint.signals_path(root)))
    ui.title(f"🔎 Scout signals for {ui.path(Path(root))}")
    if data is None:
        ui.note(f"No {fingerprint.SIGNALS_FILE}: kura's {len(signals.rules)} default rules only.")
    else:
        ui.note(f"{len(signals.rules)} rules, {from_catalog} from {location}.")
    missing = fingerprint.unobserved(offerable(catalog), signals)
    if not missing:
        ui.ok("Every tag scout could offer an artifact for is observed by some rule.")
        return errors.OK
    ui.blank()
    ui.title("Not observed by any rule")
    for tag, names in missing:
        ui.item(f"{tag}  {ui.paint(ui.names_or_count(names, 'artifact', EXAMPLES_SHOWN), 'dim')}")
    ui.blank()
    ui.step(HINT)
    ui.note("A tag no file can reveal, such as a persona, belongs under focus_only instead.")
    ui.done(f"{len(missing)} tag(s) not observed")
    return errors.OK


def _current(root):
    try:
        data = fingerprint.read_file(root)
        fingerprint.build(data)
    except fingerprint.Malformed as exc:
        raise common.Refusal(errors.DRIFT, f"Catalog signals are invalid: {exc}\n  Fix the file before adding to it.") from exc
    return data


def _add(root, args):
    rules = rules_from(args.tags, args.file or (), args.dep or (), args.contains or ())
    if not rules:
        raise common.Refusal(errors.USAGE, f"Name what observes {', '.join(args.tags)}: {HINT}")
    data, added, gates = extended(_current(root), rules, args.tags if args.gate else ())
    if not added and not gates:
        ui.ok(f"{fingerprint.SIGNALS_FILE} already holds {'that rule' if len(rules) == 1 else 'those rules'}.")
        return errors.ALREADY
    try:
        fingerprint.build(data)
    except fingerprint.Malformed as exc:
        raise common.Refusal(errors.USAGE, f"That rule would make signals.json invalid: {exc}") from exc
    location = Path(fingerprint.signals_path(root))
    for rule in added:
        ui.item(json.dumps(rule, ensure_ascii=False))
    if gates:
        ui.item(f"gates += {', '.join(gates)}")
    if args.dry_run:
        ui.note(f"Dry run: {ui.path(location)} was not changed.")
        return errors.OK
    before = snapshot(location)
    if before.kind not in ("file", "absent"):
        raise common.Refusal(errors.DRIFT, f"{location} is not a regular file.")
    payload = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()
    try:
        apply([Action("write", location, data=payload, mode=before.mode or 0o644, expected=before)])
    except Failed as exc:
        raise common.Refusal(errors.DRIFT, f"Could not write {location}: {exc.cause}") from exc
    ui.ok(f"Added {len(added)} rule(s){' and gate(s)' if gates else ''} to {ui.path(location)}.")
    return errors.OK


def run(args):
    def operation():
        _, root = common.machine(required=False)
        if not args.tags:
            if args.file or args.dep or args.contains or args.gate:
                raise common.Refusal(errors.USAGE, "Name the tag(s) the rule observes before its matcher.")
            return _show(root)
        return _add(root, args)

    return common.run_guarded(operation)
