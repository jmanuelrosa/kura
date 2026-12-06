"""`scout` at its two pure seams: what a directory earns, and what that ranks.

fingerprint.py is asked what a project is made of and scout.rank and scout.fold what
that earns, over literal artifacts so no case depends on how the catalogue is tagged.
The command's wiring across all three kinds is exercised in test_type_aware_commands.py.

Cases assert on tiers and order, never on wording.
"""

import json

import pytest

from kura import catalog as cat
from kura import fingerprint
from kura.commands import scout


def js_project(project, **dependencies):
    (project / "package.json").write_text(json.dumps({"dependencies": dependencies}))
    return project


def art(name, *groups, kind=cat.SKILL):
    """A stand-in artifact. rank() reads only the name, the type and the tags."""
    return cat.Artifact(name=name, type=kind, groups=tuple(groups))


def match(name, kind=cat.SKILL):
    return scout.Match(name=name, kind=kind, groups=(), description="", why="why", score=1.0)


def named(matches):
    return [match.name for match in matches]


def defaults_with(**extra):
    return fingerprint.build(extra)


# --- signals -----------------------------------------------------------------


def test_g1_every_default_gate_can_actually_be_detected():
    """A gate nothing can satisfy only ever subtracts, and nothing reports it."""
    signals = fingerprint.build()
    assert sorted(signals.gates - signals.emitted) == []


def test_g2_no_default_implied_tag_is_a_gate_tag():
    """rank() satisfies the gate from direct evidence alone, so this would be inert."""
    signals = fingerprint.build()
    implied = {tag for values in signals.implied.values() for tag in values}
    assert sorted(implied & signals.gates) == []


def test_every_tag_a_rule_emits_is_observable():
    signals = fingerprint.build()
    assert signals.emitted <= signals.observable


def test_a_catalogue_gate_no_rule_emits_is_refused():
    with pytest.raises(fingerprint.Malformed):
        defaults_with(gates=["terraform"])


def test_a_catalogue_implication_naming_a_gate_is_refused():
    with pytest.raises(fingerprint.Malformed):
        defaults_with(implied={"gcp": ["react"]})


@pytest.mark.parametrize(
    "extra",
    (
        {"rules": [{"tags": ["gcp"]}]},
        {"rules": [{"tags": ["gcp"], "files": ["a"], "words": {"files": ["a"], "words": ["b"]}}]},
        {"rules": [{"tags": ["gcp"], "dependencies": {"maven": ["x"]}}]},
        {"rules": [{"tags": ["gcp"], "contains": {"files": ["*.tf"], "pattern": "("}}]},
        {"rules": [{"tags": ["gcp"], "files": "cloudbuild.yaml"}]},
        {"unknown": True},
        {"version": 2},
    ),
)
def test_a_malformed_catalogue_rule_is_refused(extra):
    with pytest.raises(fingerprint.Malformed):
        fingerprint.build(extra)


def test_without_signals_json_the_defaults_apply(tmp_path):
    assert fingerprint.load(tmp_path) == fingerprint.build()


def test_unreadable_signals_json_is_refused_not_ignored(tmp_path):
    (tmp_path / fingerprint.SIGNALS_FILE).write_text("{")
    with pytest.raises(fingerprint.Malformed):
        fingerprint.load(tmp_path)


def test_a_catalogue_extends_the_defaults(tmp_path):
    rule = {"tags": ["gcp"], "files": ["cloudbuild.yaml"]}
    (tmp_path / fingerprint.SIGNALS_FILE).write_text(json.dumps({"version": 1, "rules": [rule]}))
    signals = fingerprint.load(tmp_path)
    assert rule in signals.rules
    assert "react" in signals.gates


def test_a_catalogue_can_replace_the_defaults():
    signals = fingerprint.build({"defaults": False, "rules": [{"tags": ["gcp"], "files": ["cloudbuild.yaml"]}]})
    assert signals.gates == frozenset()
    assert signals.emitted == {"gcp"} | fingerprint.GAP_TAGS


# --- fingerprint -------------------------------------------------------------


def test_a_python_dependency_matches_whatever_its_spelling(project):
    (project / "pyproject.toml").write_text('[project]\ndependencies = ["Google_Cloud.Storage>=2"]\n')
    signals = defaults_with(rules=[{"tags": ["gcp"], "dependencies": {"pypi": ["google-cloud-*"]}}])
    assert fingerprint.read(project, signals)["gcp"] == "Google_Cloud.Storage@2 in pyproject.toml"


@pytest.mark.parametrize(
    ("manifest", "content", "ecosystem", "name"),
    (
        ("requirements-dev.txt", "# tools\nanthropic==0.40\n-r base.txt\n", "pypi", "anthropic"),
        ("pyproject.toml", '[tool.poetry.dependencies]\npython = "^3.12"\nopenai = "^1"\n', "pypi", "openai"),
        ("go.mod", "module x\n\nrequire (\n\tcloud.google.com/go/storage v1.40.0 // indirect\n)\n", "go", "cloud.google.com/go/*"),
        ("Cargo.toml", '[dependencies]\naws-sdk-s3 = { version = "1.2" }\n', "cargo", "aws-sdk-*"),
    ),
)
def test_every_ecosystem_manifest_is_read(project, manifest, content, ecosystem, name):
    (project / manifest).write_text(content)
    signals = defaults_with(rules=[{"tags": ["cloud"], "dependencies": {ecosystem: [name]}}])
    assert "cloud" in fingerprint.read(project, signals)


def test_a_file_rule_matches_a_name_at_any_surveyed_depth(project):
    (project / "infra" / "terraform").mkdir(parents=True)
    (project / "infra" / "terraform" / "main.tf").write_text("")
    signals = defaults_with(rules=[{"tags": ["infrastructure"], "files": ["*.tf"]}])
    assert fingerprint.read(project, signals)["infrastructure"] == "infra/terraform/main.tf in the project"


def test_a_content_rule_cites_what_it_found(project):
    (project / "main.tf").write_text('provider "google" {\n  project = "x"\n}\n')
    signals = defaults_with(rules=[{"tags": ["gcp"], "contains": {"files": ["*.tf"], "pattern": 'provider\\s+"google"'}}])
    assert fingerprint.read(project, signals)["gcp"] == "main.tf contains 'provider \"google\"'"


def test_a_dot_directory_is_read_only_when_a_rule_names_it(project):
    workflows = project / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "deploy.yml").write_text("")
    pattern = [{"tags": ["deployment"], "files": [".github/workflows/*.yml"]}]
    assert "deployment" in fingerprint.read(project, defaults_with(rules=pattern))
    assert ".github/" not in fingerprint.survey(project).paths


def test_a_monorepo_member_counts_and_the_root_speaks_first(project):
    js_project(project, typescript="5.0.0")
    member = project / "apps" / "web"
    member.mkdir(parents=True)
    js_project(member, typescript="5.9.0", astro="5.0.0")
    direct = fingerprint.read(project)
    assert direct["typescript"] == "typescript@5.0.0 in package.json"
    assert direct["astro"] == "astro@5.0.0 in apps/web/package.json"


def test_dependencies_of_dependencies_are_not_the_project(project):
    vendored = project / "node_modules" / "astro"
    vendored.mkdir(parents=True)
    js_project(vendored, astro="5.0.0")
    assert "astro" not in fingerprint.read(project)


def test_gitlab_ci_is_ci(project):
    (project / ".gitlab-ci.yml").write_text("")
    assert "ci" not in fingerprint.read(project)


@pytest.mark.parametrize(
    ("dependency", "persona"),
    (("react-dom", "frontend"), ("astro", "frontend"), ("fastify", "backend"), ("hono", "backend"), ("@nestjs/core", "backend")),
)
def test_a_framework_names_the_seat_it_serves_directly(project, dependency, persona):
    assert persona in fingerprint.read(js_project(project, **{dependency: "1.0.0"}))


def test_bare_react_does_not_assert_the_frontend_seat(project):
    """React Native projects declare react too."""
    direct = fingerprint.read(js_project(project, react="19.0.0"))
    assert "react" in direct
    assert "frontend" not in direct


def test_an_intent_keyword_inside_another_word_is_not_evidence(project):
    (project / "docs").mkdir()
    (project / "CLAUDE.md").write_text("export function loadRoutes() {}\n")
    assert "documentation" not in fingerprint.read(project)


def test_an_intent_keyword_is_evidence_when_it_is_a_word(project):
    (project / "docs").mkdir()
    (project / "README.md").write_text("We practise TDD.\n")
    (project / "tests").mkdir()
    assert fingerprint.read(project)["testing"] == "README.md mentions 'tdd'"


# --- rank --------------------------------------------------------------------


def test_a_tech_hit_is_strong_however_many_other_tags_the_artifact_carries():
    strong, _ = scout.rank(
        [art("astro", "astro", "frontend", "backend", "testing", "review")],
        {"astro": "astro in package.json"},
        {},
        None,
    )
    assert named(strong) == ["astro"]


def test_a_lone_persona_hit_on_a_generic_artifact_is_only_a_guess():
    """A review skill tagged frontend and backend is not about a front-end project."""
    strong, consider = scout.rank(
        [art("review", "frontend", "backend", "refactoring"), art("frontend-seat", "frontend", kind=cat.BUNDLE)],
        {"frontend": "react-dom in package.json"},
        {},
        None,
    )
    assert named(strong) == ["frontend-seat"]
    assert named(consider) == ["review"]


def test_tags_no_probe_can_observe_do_not_count_against_the_fit():
    """qa and quality are invisible to scout, so the qa seat fits a project with no tests."""
    strong, _ = scout.rank(
        [art("qa", "quality", "qa", "testing", kind=cat.BUNDLE)],
        {"testing": "no test directory and no test files"},
        {},
        None,
    )
    assert named(strong) == ["qa"]


def test_the_focus_is_strong_even_on_a_poor_fit():
    strong, _ = scout.rank(
        [art("seat", "review", "frontend", "backend", "testing")],
        {"review": "requested focus 'review'"},
        {},
        "review",
    )
    assert named(strong) == ["seat"]


def test_a_rarer_tag_outranks_a_common_one():
    catalog = [art(f"f{i}", "frontend") for i in range(9)] + [art("a", "astro")]
    weights = scout.specificity(catalog)
    assert weights["astro"] > weights["frontend"]
    strong, _ = scout.rank(
        [art("generic", "frontend"), art("specific", "astro")],
        {"frontend": "e", "astro": "e"},
        {},
        None,
        weights,
    )
    assert named(strong) == ["specific", "generic"]


def test_a_closer_fit_outranks_a_looser_one_on_the_same_tag():
    _, consider = scout.rank(
        [art("loose", "frontend", "backend", "refactoring"), art("close", "frontend")],
        {},
        {"frontend": "implied"},
        None,
    )
    assert named(consider) == ["close", "loose"]


def test_the_reason_prefers_the_rarest_tag_after_tech():
    weights = {"workflow": 0.5, "documentation": 2.0}
    evidence = {"workflow": "common", "documentation": "rare"}
    assert scout.reason(["documentation", "workflow"], evidence, None, weights) == "rare"


# --- fold --------------------------------------------------------------------


def test_a_member_of_an_offered_bundle_is_folded_into_it():
    bundle, member = match("seat", cat.BUNDLE), match("checklist")
    brings = {(cat.BUNDLE, "seat"): {(cat.SKILL, "checklist"), (cat.AGENT, "seat-engineer")}}
    strong, consider = scout.fold([bundle], [member], brings)
    assert named(strong) == ["seat"]
    assert consider == []
    assert strong[0].adds == ((cat.AGENT, "seat-engineer"), (cat.SKILL, "checklist"))


def test_a_strong_member_is_never_folded_into_a_guessed_bundle():
    """--add takes the strong tier, so folding upwards would lose the member."""
    brings = {(cat.BUNDLE, "seat"): {(cat.SKILL, "checklist")}}
    strong, consider = scout.fold([match("checklist")], [match("seat", cat.BUNDLE)], brings)
    assert named(strong) == ["checklist"]
    assert named(consider) == ["seat"]


def test_an_agents_dependencies_are_folded_into_it():
    brings = {(cat.AGENT, "architect"): {(cat.SKILL, "adrs")}}
    strong, _ = scout.fold([match("adrs"), match("architect", cat.AGENT)], [], brings)
    assert named(strong) == ["architect"]


def test_matches_that_bring_each_other_both_stay():
    brings = {(cat.SKILL, "a"): {(cat.SKILL, "b")}, (cat.SKILL, "b"): {(cat.SKILL, "a")}}
    strong, _ = scout.fold([match("a"), match("b")], [], brings)
    assert named(strong) == ["a", "b"]


# --- describe ----------------------------------------------------------------


def test_a_bundle_is_described_by_its_manifest(tmp_path):
    (tmp_path / cat.BUNDLE_MARKER).write_text(json.dumps({"description": "The  frontend\nseat."}))
    bundle = cat.Bundle(name="frontend", source=tmp_path)
    assert scout.describe(bundle) == "The frontend seat."


def test_a_bundle_without_a_description_has_no_gist(tmp_path):
    (tmp_path / cat.BUNDLE_MARKER).write_text("[]")
    assert scout.describe(cat.Bundle(name="frontend", source=tmp_path)) == ""
