"""Contracts shared by release automation, documentation, and packaging checks."""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from kit_helpers import CATALOG, SHIM, TOOL
from kura import config, errors, upstream
from kura.__version__ import __version__
from kura.commands import pull

RELEASE_WORKFLOW = yaml.load((TOOL / ".github/workflows/release.yml").read_text(), Loader=yaml.BaseLoader)

_SEMVER = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$"
)


def test_package_version_is_semver():
    assert _SEMVER.match(__version__), f"__version__ is not semver: {__version__!r}"


def test_version_flag_prints_the_package_version():
    result = subprocess.run(
        [sys.executable, str(SHIM), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == errors.OK
    assert result.stdout.strip() == f"kura {__version__}"
    assert result.stderr == ""


@pytest.mark.parametrize(
    "relative",
    [".github/workflows/release.yml", ".github/workflows/test.yml"],
)
def test_workflow_smoke_tests_use_the_supported_artifact_type(relative):
    workflow = (TOOL / relative).read_text()
    assert "list --type plugin" not in workflow
    assert "list --type skill" in workflow


@pytest.mark.parametrize(
    "relative",
    [".github/workflows/test.yml", ".github/workflows/security.yml"],
)
def test_default_branch_workflows_watch_main(relative):
    workflow = (TOOL / relative).read_text()
    assert "branches: [main]" in workflow
    assert "branches: [master]" not in workflow


def test_release_workflow_leaves_a_published_tag_unchanged():
    workflow = (TOOL / ".github/workflows/release.yml").read_text()
    assert 'gh release view "$TAG"' in workflow
    assert "leaving published assets unchanged" in workflow
    assert "--clobber" not in workflow


def test_releasing_smoke_test_and_wording_use_skills():
    releasing = (TOOL / "RELEASING.md").read_text()
    assert "list --type plugin" not in releasing
    assert 'ln -s "$PWD/tests/fixtures/catalog" "$tmp/home/.config/kura/catalog"' in releasing
    assert "The first must print the skill listing." in releasing


def test_the_release_job_runs_no_third_party_python():
    for step in RELEASE_WORKFLOW["jobs"]["release"]["steps"]:
        assert "pip install" not in step.get("run", "")
        assert "pytest" not in step.get("run", "")


@pytest.mark.parametrize(
    "relative",
    [".github/workflows/release.yml", ".github/workflows/test.yml"],
)
def test_workflows_install_test_dependencies_by_hash(relative):
    workflow = (TOOL / relative).read_text()
    assert "pip install --require-hashes -r requirements-test.txt" in workflow
    assert "pip install pytest" not in workflow


def _release_step(name, job="release"):
    return next(step for step in RELEASE_WORKFLOW["jobs"][job]["steps"] if step.get("name") == name)


def _stub_release_cli(tmp_path, name, source):
    executable = tmp_path / "bin" / name
    executable.parent.mkdir(exist_ok=True)
    executable.write_text(f"#!{sys.executable}\nimport json\nimport os\nimport sys\n{source}\n")
    executable.chmod(0o755)
    return executable


def _run_release_step(tmp_path, name, job="release", **env):
    return subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", _release_step(name, job)["run"]],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_manual_release_authorization_precedes_write_permissions():
    assert not RELEASE_WORKFLOW["on"]["workflow_dispatch"]
    authorize = RELEASE_WORKFLOW["jobs"]["authorize"]["steps"]
    checkout = next(step for step in authorize if step.get("uses", "").startswith("actions/checkout@"))
    check_actor = _release_step("Authorize release", "authorize")
    check_tag = _release_step("Validate release tag", "authorize")
    assert authorize.index(check_actor) < authorize.index(checkout) < authorize.index(check_tag)
    assert checkout["if"] == "github.event_name == 'workflow_dispatch'"
    assert checkout["with"] == {"ref": "${{ github.sha }}", "fetch-depth": "0", "persist-credentials": "false"}
    assert check_tag["shell"] == "bash"
    assert RELEASE_WORKFLOW["on"]["push"]["tags"] == ["v*"]
    assert RELEASE_WORKFLOW["permissions"] == {"contents": "read"}
    assert RELEASE_WORKFLOW["jobs"]["test"]["needs"] == "authorize"
    assert "permissions" not in RELEASE_WORKFLOW["jobs"]["test"]
    assert RELEASE_WORKFLOW["jobs"]["release"]["needs"] == ["authorize", "test"]
    assert RELEASE_WORKFLOW["jobs"]["release"]["permissions"] == {
        "contents": "write",
        "id-token": "write",
        "attestations": "write",
    }
    assert RELEASE_WORKFLOW["concurrency"]["cancel-in-progress"] == "false"
    assert "if" not in _release_step("Authorize release", "authorize")
    assert _release_step("Prepare release version")["if"] == "github.event_name == 'workflow_dispatch'"
    assert _release_step("Create release commit and tag")["if"] == "github.event_name == 'workflow_dispatch'"
    steps = RELEASE_WORKFLOW["jobs"]["release"]["steps"]
    names = [step.get("name") for step in steps]
    for check in ("Build release assets", "Smoke-test release asset", "Attest build provenance"):
        assert names.index("Create release commit and tag") > names.index(check)
    assert names.index("Publish GitHub release") > names.index("Create release commit and tag")
    assert "version" in (TOOL / "RELEASING.md").read_text()


@pytest.mark.parametrize("event,ref", [("workflow_dispatch", "refs/heads/default"), ("push", "refs/tags/v0.8.0")])
@pytest.mark.parametrize(
    "permission,rerun_permission,allowed",
    [
        ("admin", "admin", True),
        ("write", "admin", False),
        ("maintain", "admin", False),
        ("admin", "write", False),
        ("admin", "read", False),
        ("api-error", "admin", False),
    ],
)
def test_release_requires_both_actors_to_be_admins(tmp_path, event, ref, permission, rerun_permission, allowed):
    _stub_release_cli(
        tmp_path,
        "gh",
        """user = sys.argv[2].split('/')[-2]
permission = json.loads(os.environ['PERMISSIONS'])[user]
if permission == 'api-error':
    sys.exit(1)
print(permission)""",
    )
    result = _run_release_step(
        tmp_path,
        "Authorize release",
        "authorize",
        EVENT_NAME=event,
        GH_REPO="owner/repo",
        ACTOR="starter",
        TRIGGERING_ACTOR="rerunner",
        REF=ref,
        DEFAULT_REF="refs/heads/default",
        PERMISSIONS=json.dumps({"starter": permission, "rerunner": rerun_permission}),
    )
    assert (result.returncode == 0) == allowed, result.stderr


def test_manual_release_refuses_a_non_default_branch_before_calling_the_api(tmp_path):
    _stub_release_cli(tmp_path, "gh", "raise AssertionError('the API must not be called')")
    result = _run_release_step(
        tmp_path,
        "Authorize release",
        "authorize",
        EVENT_NAME="workflow_dispatch",
        REF="refs/heads/feature/release",
        DEFAULT_REF="refs/heads/default",
    )
    assert result.returncode != 0
    assert "Manual releases must run from" in result.stderr
    assert "AssertionError" not in result.stderr


@pytest.mark.parametrize("tag,valid", [
    ("v0.8.0", True), ("v1.0.0-rc.1", True), ("v01.8.0", False), ("not-a-version", False),
])
def test_tag_push_keeps_its_explicit_version(tmp_path, tag, valid):
    output = tmp_path / "output"
    result = _run_release_step(
        tmp_path, "Validate release tag", "authorize",
        EVENT_NAME="push", REF_NAME=tag, GITHUB_OUTPUT=str(output),
    )
    assert (result.returncode == 0) == valid, result.stderr
    if valid:
        assert output.read_text() == f"tag={tag}\n"
    else:
        assert not output.exists()


@pytest.fixture
def release_repo(tmp_path):
    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Release Test", "-c", "user.email=test@example.test", *args],
            cwd=tmp_path, text=True, stderr=subprocess.PIPE,
        ).strip()

    git("init", "-b", "main")
    version_file = tmp_path / "kura/__version__.py"
    version_file.parent.mkdir()
    version_file.write_text('__version__ = "0.11.0"\n')
    git("add", "kura/__version__.py")
    git("commit", "-m", "feat: first release")
    return git


def _next_release(tmp_path, *published):
    return subprocess.run(
        [sys.executable, str(TOOL / ".github/scripts/next-release.py")],
        input="\n".join(published), cwd=tmp_path, capture_output=True, text=True, check=False,
    )


@pytest.mark.parametrize("messages,expected", [
    (["fix: improve release checks"], "v0.12.1"),
    (["feat(release):calculate a version", "fix: improve release checks"], "v0.13.0"),
    (["feat: add a flag", "fix(cli)!: remove an option"], "v1.0.0"),
    (["fix: remove an option\n\nBREAKING CHANGE: the option is gone"], "v1.0.0"),
])
def test_next_release_bumps_from_the_highest_published_stable_version(tmp_path, release_repo, messages, expected):
    release_repo("tag", "v0.12.0")
    for message in messages:
        release_repo("commit", "--allow-empty", "-m", message)
    release_repo("tag", "v2.0.0")
    result = _next_release(tmp_path, "v0.12.0", "v0.9.9", "v3.0.0-rc.1")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n"


def test_next_release_starts_at_v0_1_0_without_a_published_stable_tag(tmp_path, release_repo):
    result = _next_release(tmp_path, "v0.1.0-rc.1")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "v0.1.0\n"


@pytest.mark.parametrize("extra_change, new_commit", [(False, True), (False, False), (True, True)])
def test_next_release_checks_the_version_only_tag_parent(tmp_path, release_repo, extra_change, new_commit):
    release_repo("switch", "--detach")
    (tmp_path / "kura/__version__.py").write_text('__version__ = "0.12.0"\n')
    release_repo("add", "kura/__version__.py")
    if extra_change:
        (tmp_path / "extra.txt").touch()
        release_repo("add", "extra.txt")
    release_repo("commit", "-m", "chore: release 0.12.0")
    release_repo("tag", "v0.12.0")
    release_repo("switch", "main")
    if new_commit:
        release_repo("commit", "--allow-empty", "-m", "fix: improve release checks")

    result = _next_release(tmp_path, "v0.12.0")
    if extra_change or not new_commit:
        assert result.returncode != 0
        assert "v0.12.0" in result.stderr
        assert not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "v0.12.1\n"


def test_manual_dispatch_calculates_its_tag_from_published_releases(tmp_path, release_repo):
    release_repo("tag", "v0.12.0")
    release_repo("commit", "--allow-empty", "-m", "feat: add version calculation")
    script = Path(".github/scripts/next-release.py")
    (tmp_path / script.parent).mkdir(parents=True)
    shutil.copyfile(TOOL / script, tmp_path / script)
    _stub_release_cli(tmp_path, "gh", """assert sys.argv[1:4] == ['api', '--paginate', 'repos/owner/repo/releases?per_page=100']
assert sys.argv[4:] == ['--jq', '.[] | select(.draft == false and .prerelease == false) | .tag_name']
print('v0.12.0')""")
    (tmp_path / "bin/python3").symlink_to(sys.executable)
    output = tmp_path / "output"
    result = _run_release_step(
        tmp_path, "Validate release tag", "authorize", EVENT_NAME="workflow_dispatch",
        GH_REPO="owner/repo", REF_NAME="main", GITHUB_OUTPUT=str(output),
    )
    assert result.returncode == 0, result.stderr
    assert output.read_text() == "tag=v0.13.0\n"


def test_manual_dispatch_does_not_guess_a_version_if_release_lookup_fails(tmp_path):
    _stub_release_cli(tmp_path, "gh", "sys.exit(1)")
    _stub_release_cli(tmp_path, "python3", "print('v0.1.0')")
    output = tmp_path / "output"
    result = _run_release_step(
        tmp_path, "Validate release tag", "authorize", EVENT_NAME="workflow_dispatch",
        GH_REPO="owner/repo", REF_NAME="main", GITHUB_OUTPUT=str(output),
    )
    assert result.returncode != 0
    assert not output.exists()


@pytest.mark.parametrize("exists", ["false", "true", "api-error"])
def test_release_prepares_only_a_new_tag_version(tmp_path, exists):
    _stub_release_cli(
        tmp_path,
        "gh",
        """exists = os.environ['TAG_EXISTS']
if exists == 'api-error':
    sys.exit(1)
print(exists)""",
    )
    (tmp_path / "bin" / "python").symlink_to(sys.executable)
    path = tmp_path / "kura" / "__version__.py"
    path.parent.mkdir()
    source = '"""Release version."""\n\n__version__ = "0.7.0"\n'
    path.write_text(source)
    result = _run_release_step(
        tmp_path,
        "Prepare release version",
        GH_REPO="owner/repo",
        TAG="v0.8.0",
        TAG_EXISTS=exists,
    )
    if exists == "false":
        assert result.returncode == 0, result.stderr
        assert path.read_text() == source.replace("0.7.0", "0.8.0")
    else:
        assert result.returncode != 0
        assert path.read_text() == source


@pytest.mark.parametrize("changed", [True, False])
def test_release_pushes_only_its_tag_without_changing_the_default_branch(tmp_path, changed):
    log = tmp_path / "commands"
    _stub_release_cli(
        tmp_path,
        "git",
        """with open(os.environ['COMMAND_LOG'], 'a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
if sys.argv[1:4] == ['diff', '--cached', '--quiet']:
    sys.exit(1 if os.environ['VERSION_CHANGED'] == 'true' else 0)""",
    )
    _stub_release_cli(tmp_path, "gh", "if sys.argv[1] == 'api':\n    print(123)")
    result = _run_release_step(
        tmp_path,
        "Create release commit and tag",
        TAG="v0.8.0",
        GITHUB_SERVER_URL="https://github.com",
        COMMAND_LOG=str(log),
        VERSION_CHANGED=str(changed).lower(),
    )
    assert result.returncode == 0, result.stderr
    commands = [json.loads(line) for line in log.read_text().splitlines()]
    assert commands[0] == ["add", "--", "kura/__version__.py"]
    assert [command for command in commands if command[0] == "push"] == [
        ["push", "origin", "refs/tags/v0.8.0"]
    ]
    assert ["tag", "v0.8.0"] in commands
    commits = [command for command in commands if "commit" in command]
    assert len(commits) == int(changed)
    if changed:
        assert commits[0][-3:] == ["commit", "-m", "chore: release 0.8.0"]


@pytest.mark.parametrize("exists,ready,action", [(False, False, "create"), (True, False, "upload"), (True, True, None)])
def test_release_publication_preserves_existing_assets(tmp_path, exists, ready, action):
    log = tmp_path / "commands"
    _stub_release_cli(
        tmp_path,
        "gh",
        """args = sys.argv[1:]
with open(os.environ['COMMAND_LOG'], 'a') as stream:
    stream.write(json.dumps(args) + '\\n')
if args[:2] == ['release', 'view']:
    if os.environ['RELEASE_EXISTS'] == 'false':
        sys.exit(1)
    if '--json' in args:
        print(os.environ['ASSETS_READY'])""",
    )
    result = _run_release_step(
        tmp_path,
        "Publish GitHub release",
        TAG="v0.8.0",
        COMMAND_LOG=str(log),
        RELEASE_EXISTS=str(exists).lower(),
        ASSETS_READY=str(ready).lower(),
    )
    assert result.returncode == 0, result.stderr
    commands = [json.loads(line) for line in log.read_text().splitlines()]
    mutations = [command for command in commands if command[1] in ("create", "upload")]
    if action is None:
        assert mutations == []
    else:
        assert len(mutations) == 1
        assert mutations[0][:3] == ["release", action, "v0.8.0"]
        assert "dist/kura" in mutations[0]
        assert "dist/kura.sha256" in mutations[0]
        assert "--clobber" not in mutations[0]


_HOMEBREW_CHECK = "Check the latest stable release asset"
_HOMEBREW_PROPOSE = "Propose the formula update"
_TAP_TAG = "v2.3.4"
_TAP_DIGEST = "76543210fedcba98" * 4


def test_homebrew_only_mints_a_tap_write_token_after_manual_release_validation():
    job = RELEASE_WORKFLOW["jobs"]["homebrew"]
    assert job["if"] == "github.event_name == 'workflow_dispatch'"
    assert set(job["needs"]) == {"authorize", "release"}
    assert job["environment"] == "homebrew-tap"
    assert job["permissions"] == {"contents": "read"}
    assert job["env"]["TAG"] == "${{ needs.authorize.outputs.tag }}"
    assert job["env"]["TAP"] == "${{ github.repository_owner }}/homebrew-tap"

    check = _release_step(_HOMEBREW_CHECK, "homebrew")
    reauthorize = _release_step("Re-authorize the triggering actor", "homebrew")
    token = _release_step("Create a tap-scoped token", "homebrew")
    propose = _release_step(_HOMEBREW_PROPOSE, "homebrew")
    steps = job["steps"]
    assert steps.index(check) < steps.index(reauthorize) < steps.index(token) < steps.index(propose)
    assert check["env"]["GH_TOKEN"] == reauthorize["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert re.fullmatch(r"actions/create-github-app-token@[0-9a-f]{40}", token["uses"])
    assert token["with"] == {
        "client-id": "${{ vars.TAP_APP_CLIENT_ID }}",
        "private-key": "${{ secrets.TAP_APP_PRIVATE_KEY }}",
        "owner": "${{ github.repository_owner }}",
        "repositories": "homebrew-tap",
        "permission-contents": "write",
        "permission-pull-requests": "write",
    }
    digest_output = f"steps.{check['id']}.outputs.sha256"
    assert reauthorize["if"] == token["if"] == propose["if"] == f"{digest_output} != ''"
    assert propose["env"]["GH_TOKEN"] == f"${{{{ steps.{token['id']}.outputs.token }}}}"
    assert propose["env"]["SHA256"] == f"${{{{ {digest_output} }}}}"


@pytest.mark.parametrize("permission,allowed", [("admin", True), ("write", False)])
def test_homebrew_reauthorizes_the_triggering_actor_before_tap_writes(tmp_path, permission, allowed):
    _stub_release_cli(
        tmp_path, "gh", """assert sys.argv[1:3] == ['api', 'repos/example/kura/collaborators/rerunner/permission']
print(os.environ['PERMISSION'])""",
    )
    result = _run_release_step(
        tmp_path, "Re-authorize the triggering actor", "homebrew",
        GH_REPO="example/kura", TRIGGERING_ACTOR="rerunner", PERMISSION=permission,
    )
    assert (result.returncode == 0) == allowed
    if not allowed:
        assert "must be a repository admin" in result.stderr


def _run_homebrew_step(tmp_path, name, **env):
    bin_dir = tmp_path / "bin"
    for command in ("bash", "awk", "sort", "tail"):
        (bin_dir / command).symlink_to(shutil.which(command))
    (bin_dir / "python3").symlink_to(sys.executable)
    return _run_release_step(
        tmp_path, name, "homebrew", PATH=str(bin_dir), RUNNER_TEMP=str(tmp_path),
        GITHUB_REPOSITORY="example/kura", GITHUB_SERVER_URL="https://github.example",
        **{"TAG": _TAP_TAG, **env},
    )


def _check_homebrew_release(tmp_path, tag, latest, assets, other_releases=()):
    log = tmp_path / "release-reads"
    output = tmp_path / "github-output"
    output.touch()
    _stub_release_cli(
        tmp_path, "gh", """args = sys.argv[1:]
with open(os.environ['COMMAND_LOG'], 'a') as stream:
    stream.write(args[0] + '\\n')
if args[0] == 'release':
    assert args[1:3] == ['view', os.environ['TAG']], args
    assert args[args.index('--repo') + 1] == os.environ['GITHUB_REPOSITORY'], args
    print(os.environ['RELEASE'])
else:
    assert args[:3] == ['api', '--paginate', f"repos/{os.environ['GITHUB_REPOSITORY']}/releases"], args
    assert args[4] == '.[] | select(.draft == false and .prerelease == false) | .tag_name', args
    for release in json.loads(os.environ['RELEASES']):
        if not (release.get('draft') or release.get('prerelease')):
            print(release['tag_name'])""",
    )
    # Bind the jq double to the digest query so changes to the selector cannot silently pass.
    _stub_release_cli(
        tmp_path, "jq", r'''import re
options, query = sys.argv[1:]
assert options == '-er', sys.argv
assert ' '.join(query.split()) == (
    '[.assets[] | select(.name == "kura" and .state == "uploaded") | .digest] '
    r'| select(length == 1) | .[0] | strings | select(test("\\Asha256:[0-9a-f]{64}\\z"))'
), f'unexpected digest query: {query}'
digests = [a.get('digest') for a in json.load(sys.stdin)['assets'] if (a['name'], a['state']) == ('kura', 'uploaded')]
if len(digests) != 1 or not isinstance(digests[0], str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digests[0]):
    sys.exit(4)
print(digests[0])''',
    )
    result = _run_homebrew_step(
        tmp_path, _HOMEBREW_CHECK, TAG=tag, COMMAND_LOG=str(log), GITHUB_OUTPUT=str(output),
        RELEASES=json.dumps([*other_releases, {"tag_name": latest}]), RELEASE=json.dumps({"assets": assets}),
    )
    reads = log.read_text().splitlines() if log.exists() else []
    return result, output, reads


def _release_asset(digest, *, name="kura", state="uploaded"):
    return {"name": name, "state": state, "digest": digest}


def test_homebrew_exports_the_exact_sha256_from_the_uploaded_kura_asset(tmp_path):
    result, output, reads = _check_homebrew_release(tmp_path, _TAP_TAG, _TAP_TAG, [
        _release_asset("sha256:" + "a" * 64, name="kura.sha256"),
        _release_asset("sha256:" + "b" * 64, state="starter"),
        _release_asset(f"sha256:{_TAP_DIGEST}"),
    ])
    assert result.returncode == 0, result.stderr
    assert output.read_text() == f"sha256={_TAP_DIGEST}\n"
    assert reads == ["api", "release"]


def test_homebrew_selects_the_highest_stable_version(tmp_path):
    result, output, _ = _check_homebrew_release(tmp_path, "v2.10.0", "v2.10.0", [
        _release_asset(f"sha256:{_TAP_DIGEST}"),
    ], other_releases=[
        {"tag_name": "v2.9.0"},
        {"tag_name": "v9.0.0-rc.1"},
        {"tag_name": "v9.0.0", "prerelease": True},
        {"tag_name": "v8.0.0", "draft": True},
    ])
    assert result.returncode == 0, result.stderr
    assert output.read_text() == f"sha256={_TAP_DIGEST}\n"


@pytest.mark.parametrize("tag,reads_expected", [
    pytest.param("v2.3.3", 1, id="older-stable"),
    pytest.param("v2.3.4-rc.1", 0, id="release-candidate"),
    pytest.param("v02.3.4", 0, id="leading-zero"),
])
def test_homebrew_skips_ineligible_tags_without_enabling_tap_writes(tmp_path, tag, reads_expected):
    result, output, reads = _check_homebrew_release(
        tmp_path, tag, _TAP_TAG, [_release_asset(f"sha256:{_TAP_DIGEST}")],
    )
    assert result.returncode == 0, result.stderr
    assert len(reads) == reads_expected, reads
    assert output.read_text() == ""


@pytest.mark.parametrize("assets", [
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST}", name="kura.sha256")], id="missing-kura"),
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST}", state="starter")], id="not-uploaded"),
    pytest.param([{"name": "kura", "state": "uploaded"}], id="missing-digest"),
    pytest.param([_release_asset(42)], id="non-string-digest"),
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST}")] * 2, id="ambiguous-asset"),
    pytest.param([_release_asset(f"sha512:{_TAP_DIGEST}")], id="wrong-algorithm"),
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST[:-1]}")], id="short-digest"),
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST}0")], id="long-digest"),
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST.upper()}")], id="uppercase-hex"),
    pytest.param([_release_asset(f"sha256:{_TAP_DIGEST}\n")], id="trailing-newline"),
])
def test_homebrew_fails_closed_on_missing_or_invalid_release_assets(tmp_path, assets):
    result, output, _ = _check_homebrew_release(tmp_path, _TAP_TAG, _TAP_TAG, assets)
    assert result.returncode == 1, result.stderr
    assert "no uploaded kura asset with a valid SHA-256 digest" in result.stderr
    assert "AssertionError" not in result.stderr, result.stderr
    assert output.read_text() == ""


_TAP = "example/homebrew-tap"
_TAP_API = f"repos/{_TAP}"
_TAP_BRANCH = f"ci/kura-{_TAP_TAG}"
_FORMULA_API = f"{_TAP_API}/contents/Formula/kura.rb"
_TAP_PR = f"https://github.example/{_TAP}/pull/7"


def _tap_formula(tag, digest):
    return f'''class Kura < Formula
  desc "An example formula"
  url "https://github.example/example/kura/releases/download/{tag}/kura", using: :nounzip
  sha256 "{digest}"

  resource "other" do
    url "https://example.test/other.tar.gz"
    sha256 "{'c' * 64}"
  end
end
'''


def _propose_tap_formula(
    tmp_path, base_formula, branch_formula=None, *, existing_pr="", branch_sha="branch-commit",
    retry_is_current=True, base_branch="trunk",
):
    def blob(formula, sha):
        return json.dumps({
            "type": "file", "encoding": "base64", "sha": sha,
            "content": base64.encodebytes(formula.encode()).decode(),
        })

    log = tmp_path / "writes"
    responses = {
        _TAP_API: base_branch,
        f"{_TAP_API}/pulls": existing_pr,
        f"{_TAP_API}/branches/trunk": "base-commit",
        f"{_FORMULA_API}@base-commit": blob(base_formula, "base-blob"),
        f"{_TAP_API}/git/matching-refs/heads/{_TAP_BRANCH}": json.dumps([] if branch_formula is None else [
            {"ref": f"refs/heads/{_TAP_BRANCH}", "object": {"sha": branch_sha}},
        ]),
        f"{_TAP_API}/compare/base-commit...{branch_sha}": json.dumps(retry_is_current),
    }
    if branch_formula is not None and branch_sha != "base-commit":
        responses[f"{_FORMULA_API}@{branch_sha}"] = blob(branch_formula, "branch-blob")
    _stub_release_cli(
        tmp_path, "gh", """assert sys.argv[1] == 'api', sys.argv
args = sys.argv[2:]
fields = dict(args[i+1].split('=', 1) for i, arg in enumerate(args) if arg in ('-f', '-F'))
method, endpoint = args[1:3] if args[0] == '--method' else ('POST' if fields else 'GET', args[0])
if method == 'GET':
    if endpoint.endswith('/pulls'):
        assert 'base' not in fields, fields
    key = endpoint + ('@' + fields['ref'] if 'ref' in fields else '')
    response = json.loads(os.environ['API_RESPONSES'])[key]
    if 'ref' in fields and '--jq' in args:
        response = json.loads(response)['content'].replace('\\n', '')
    print(response)
else:
    with open(os.environ['WRITE_LOG'], 'a') as stream:
        stream.write(json.dumps([method, endpoint, fields]) + '\\n')
    if method == 'POST' and endpoint.endswith('/pulls'):
        print(os.environ['TAP_PR'])""",
    )
    _stub_release_cli(
        tmp_path, "jq", """from urllib.parse import quote
args = sys.argv[1:]
if args[:3] == ['-rn', '--arg', 'name']:
    print(quote(args[3], safe=''))
elif args[:3] == ['-r', '--arg', 'ref']:
    for ref in json.load(sys.stdin):
        if ref['ref'] == args[3]:
            print(ref['object']['sha'])
else:
    assert args[:2] == ['-er', '.sha'], args
    with open(args[2]) as stream:
        print(json.load(stream)['sha'])""",
    )
    result = _run_homebrew_step(
        tmp_path, _HOMEBREW_PROPOSE, TAP=_TAP, SHA256=_TAP_DIGEST,
        API_RESPONSES=json.dumps(responses), WRITE_LOG=str(log), TAP_PR=_TAP_PR,
    )
    writes = []
    for line in log.read_text().splitlines() if log.exists() else []:
        method, endpoint, fields = json.loads(line)
        payload = {key: value for key, value in fields.items() if key not in ("message", "title", "body")}
        if "content" in payload:
            payload["content"] = base64.b64decode(payload["content"], validate=True).decode()
        writes.append((method, endpoint, payload))
    return result, writes


@pytest.mark.parametrize("phase,actions", [
    pytest.param("fresh", ["branch", "formula", "pr"], id="fresh"),
    pytest.param("branch-only", ["formula", "pr"], id="retry-after-branch-creation"),
    pytest.param("formula-written", ["pr"], id="retry-after-formula-update"),
])
def test_homebrew_proposes_only_the_formula_url_and_checksum_change(tmp_path, phase, actions):
    old = _tap_formula("v2.3.3", "a" * 64)
    updated = _tap_formula(_TAP_TAG, _TAP_DIGEST)
    branch_formula = {"fresh": None, "branch-only": old, "formula-written": updated}[phase]
    branch_sha = "base-commit" if phase == "branch-only" else "branch-commit"
    result, writes = _propose_tap_formula(tmp_path, old, branch_formula, branch_sha=branch_sha)

    assert result.returncode == 0, result.stderr
    expected = {
        "branch": ("POST", f"{_TAP_API}/git/refs", {"ref": f"refs/heads/{_TAP_BRANCH}", "sha": "base-commit"}),
        "formula": ("PUT", _FORMULA_API, {
            "branch": _TAP_BRANCH, "sha": "base-blob", "content": updated,
        }),
        "pr": ("POST", f"{_TAP_API}/pulls", {"head": _TAP_BRANCH, "base": "trunk"}),
    }
    assert writes == [expected[action] for action in actions]
    assert result.stdout.strip() == _TAP_PR


def test_homebrew_leaves_the_tap_untouched_if_the_default_branch_is_current(tmp_path):
    result, writes = _propose_tap_formula(tmp_path, _tap_formula(_TAP_TAG, _TAP_DIGEST))
    assert result.returncode == 0, result.stderr
    assert writes == []


def test_homebrew_rerun_reuses_an_existing_pr_without_writing_to_the_tap(tmp_path):
    result, writes = _propose_tap_formula(tmp_path, _tap_formula("v2.3.3", "a" * 64), existing_pr=_TAP_PR)
    assert result.returncode == 0, result.stderr
    assert writes == []
    assert _TAP_PR in result.stdout


def test_homebrew_refuses_to_reuse_a_stale_branch(tmp_path):
    result, writes = _propose_tap_formula(
        tmp_path, _tap_formula("v2.3.3", "a" * 64), _tap_formula(_TAP_TAG, _TAP_DIGEST),
        retry_is_current=False,
    )
    assert result.returncode == 1, result.stderr
    assert "diverged from trunk" in result.stderr
    assert writes == []


def test_homebrew_refuses_to_update_a_colliding_default_branch(tmp_path):
    result, writes = _propose_tap_formula(tmp_path, _tap_formula("v2.3.3", "a" * 64), base_branch=_TAP_BRANCH)
    assert result.returncode == 1, result.stderr
    assert "Refusing to update the tap default branch" in result.stderr
    assert writes == []


@pytest.mark.parametrize("before,after,reason", [
    pytest.param(", using: :nounzip", "", "canonical url declaration", id="changed-url-format"),
    pytest.param('  sha256 "', f'  sha256 "{"b" * 64}"\n  sha256 "', "canonical sha256 declaration", id="duplicate-sha"),
    pytest.param('  url "', '  version "2.3.3"\n  url "', "must infer its version", id="explicit-version"),
])
def test_homebrew_refuses_formula_format_drift_before_writing(tmp_path, before, after, reason):
    drifted = _tap_formula("v2.3.3", "a" * 64).replace(before, after, 1)
    result, writes = _propose_tap_formula(tmp_path, drifted)
    assert result.returncode == 1, result.stderr
    assert reason in result.stderr
    assert writes == []


def test_release_shell_steps_have_valid_bash_syntax():
    for job in RELEASE_WORKFLOW["jobs"].values():
        for step in job["steps"]:
            if "run" in step:
                result = subprocess.run(
                    ["bash", "-n"],
                    input=step["run"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert result.returncode == 0, f"{step['name']}: {result.stderr}"


def _catalog_at(destination):
    return Path(shutil.copytree(CATALOG, destination))


def _args(command, names=()):
    return SimpleNamespace(command=command, type="skill", names=list(names))


def _unexpected_fetch(repo, branch, destination):
    raise AssertionError(f"unexpected fetch of {repo}")


def test_update_without_machine_configuration_refuses_before_mutating_fallback(
    tmp_path, monkeypatch, capsys
):
    home = tmp_path / "home"
    catalog = _catalog_at(config.catalog_path(home))
    skill = catalog / "skills" / "brainstorming" / "SKILL.md"
    registry = catalog / "skill-registry.json"
    before = skill.read_bytes(), registry.read_bytes()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(upstream, "fetch", _unexpected_fetch)

    code = pull.run(_args("update"))

    assert code == errors.NO_PROJECT
    assert (skill.read_bytes(), registry.read_bytes()) == before
    assert "machine configuration does not exist" in capsys.readouterr().err.lower()


def test_outdated_uses_the_fixed_catalog_without_machine_configuration(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    _catalog_at(config.catalog_path(home))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(upstream, "fetch", _unexpected_fetch)

    code = pull.run(_args("outdated", ["coderabbit"]))

    assert code == errors.OK
    assert "coderabbit" in capsys.readouterr().out


def test_missing_fixed_catalog_names_the_path_and_config_remedy(tmp_path):
    with pytest.raises(config.Malformed) as raised:
        config.effective_catalog(tmp_path)
    assert str(config.catalog_path(tmp_path)) in str(raised.value)
    assert "kura config" in str(raised.value)


def test_packaging_check_uses_the_interpreter_stdlib_inventory():
    packaging_test = (TOOL / "tests" / "test_packaging.py").read_text()
    assert "sys.stdlib_module_names" in packaging_test
    assert "ast.parse" in packaging_test
    assert "third_party =" not in packaging_test
