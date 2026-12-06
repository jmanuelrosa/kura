"""`kura signals` and the doctor note it answers.

Both read the catalogue's registries and its signals.json, so every case builds a
small catalogue of its own rather than leaning on the fixture's tags.
"""

import json

import pytest

from kura import catalog as cat
from kura import cli, config, errors, fingerprint
from kura.commands import signals
from kit_helpers import register


@pytest.fixture
def catalogue(home, project, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.chdir(project)
    root = home / "catalog"
    (root / "skills").mkdir(parents=True)
    for name, fields in (
        ("gcp-deploy", {"groups": ["gcp"]}),
        ("gcp-iam", {"groups": ["gcp"]}),
        ("pm-brief", {"groups": ["pm"]}),
        ("astro-kit", {"groups": ["astro"]}),
    ):
        skill(root, name, **fields)
    link = home / ".config" / "kura" / "catalog"
    link.unlink()
    link.symlink_to(root, target_is_directory=True)
    config.write(config.Config(("claude",)), home)
    return root


def skill(root, name, **fields):
    (root / "skills" / name).mkdir()
    (root / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {name}\n---\n")
    register(root, cat.SKILL, name, **fields)


def saved(root):
    return json.loads((root / fingerprint.SIGNALS_FILE).read_text())


# --- pure --------------------------------------------------------------------


def test_files_and_dependencies_each_form_one_rule_and_contains_its_own():
    rules = signals.rules_from(
        ["gcp"],
        files=["cloudbuild.yaml", "app.yaml"],
        deps=["npm:@google-cloud/*", "pypi:google-cloud-*", "npm:firebase-admin"],
        contains=['*.tf:provider\\s+"google"', "*.yaml:kind: Service"],
    )
    assert rules == [
        {"tags": ["gcp"], "files": ["cloudbuild.yaml", "app.yaml"]},
        {"tags": ["gcp"], "dependencies": {"npm": ["@google-cloud/*", "firebase-admin"], "pypi": ["google-cloud-*"]}},
        {"tags": ["gcp"], "contains": {"files": ["*.tf"], "pattern": 'provider\\s+"google"'}},
        {"tags": ["gcp"], "contains": {"files": ["*.yaml"], "pattern": "kind: Service"}},
    ]


def test_a_gate_kura_already_ships_is_not_added_again():
    _, added, gates = signals.extended(None, [], ["react", "gcp"])
    assert added == []
    assert gates == ["gcp"]


def test_unobserved_skips_broad_and_focus_only_tags():
    arts = [cat.Artifact(name="a", type=cat.SKILL, groups=("pm", "engineering", "seo"))]
    sig = fingerprint.build({"focus_only": ["seo"]})
    assert fingerprint.unobserved(arts, sig) == [("pm", ["a"])]


# --- show --------------------------------------------------------------------


def test_bare_signals_lists_unobserved_tags_most_carried_first(catalogue, capsys):
    skill(catalogue, "commit", groups=["release"], **{"global": True})
    assert cli.main(["signals"]) == errors.OK
    out = capsys.readouterr().out
    assert out.index("gcp") < out.index("pm")
    assert "release" not in out, "a global root is never offered, so its tags do not count"
    assert "astro  " not in out


def test_focus_only_tags_are_not_reported(catalogue, capsys):
    (catalogue / "signals.json").write_text(json.dumps({"focus_only": ["pm", "gcp"]}))
    assert cli.main(["signals"]) == errors.OK
    assert "Every tag" in capsys.readouterr().out


# --- add ---------------------------------------------------------------------


def test_adding_a_rule_creates_signals_json_and_scout_can_load_it(catalogue, project):
    assert cli.main(["signals", "gcp", "--file", "cloudbuild.yaml", "--gate"]) == errors.OK

    data = saved(catalogue)
    assert data["version"] == fingerprint.SIGNALS_VERSION
    assert data["rules"] == [{"tags": ["gcp"], "files": ["cloudbuild.yaml"]}]
    assert data["gates"] == ["gcp"]
    (project / "cloudbuild.yaml").write_text("")
    assert "gcp" in fingerprint.read(project, fingerprint.load(catalogue))


def test_adding_keeps_what_the_file_already_holds(catalogue):
    (catalogue / "signals.json").write_text(json.dumps({"version": 1, "focus_only": ["pm"], "rules": [{"tags": ["x"], "files": ["x"]}]}))
    assert cli.main(["signals", "gcp", "--dep", "pypi:google-cloud-*"]) == errors.OK
    data = saved(catalogue)
    assert data["focus_only"] == ["pm"]
    assert [rule["tags"] for rule in data["rules"]] == [["x"], ["gcp"]]


def test_the_same_rule_twice_is_already(catalogue):
    assert cli.main(["signals", "gcp", "--file", "cloudbuild.yaml"]) == errors.OK
    assert cli.main(["signals", "gcp", "--file", "cloudbuild.yaml"]) == errors.ALREADY


@pytest.mark.parametrize(
    "argv",
    (
        ["signals", "gcp"],
        ["signals", "--file", "cloudbuild.yaml"],
        ["signals", "gcp", "--dep", "google-cloud"],
        ["signals", "gcp", "--dep", "maven:google-cloud"],
        ["signals", "gcp", "--contains", "*.tf:("],
    ),
)
def test_an_unusable_request_is_refused_and_writes_nothing(catalogue, argv):
    assert cli.main(argv) == errors.USAGE
    assert not (catalogue / "signals.json").exists()


def test_an_invalid_existing_file_is_drift_and_left_alone(catalogue):
    (catalogue / "signals.json").write_text("{")
    assert cli.main(["signals", "gcp", "--file", "x"]) == errors.DRIFT
    assert (catalogue / "signals.json").read_text() == "{"


def test_dry_run_writes_nothing(catalogue, capsys):
    assert cli.main(["signals", "gcp", "--file", "cloudbuild.yaml", "--dry-run"]) == errors.OK
    assert not (catalogue / "signals.json").exists()
    assert "cloudbuild.yaml" in capsys.readouterr().out


# --- doctor ------------------------------------------------------------------


def test_doctor_notes_an_unobserved_tag_without_failing(catalogue, capsys):
    assert cli.main(["doctor"]) == errors.OK
    out = capsys.readouterr().out
    assert "tag 'gcp'" in out
    assert "kura signals gcp" in out


def test_doctor_stops_noting_a_tag_once_a_rule_observes_it(catalogue, capsys):
    assert cli.main(["signals", "gcp", "--file", "cloudbuild.yaml"]) == errors.OK
    capsys.readouterr()
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "tag 'gcp'" not in out
    assert "tag 'pm'" in out


def test_doctor_reports_invalid_signals_as_a_problem(catalogue, capsys):
    (catalogue / "signals.json").write_text(json.dumps({"gates": ["nothing-emits-this"]}))
    assert cli.main(["doctor"]) == errors.DRIFT
    assert "Scout signals" in capsys.readouterr().out
