import re
import subprocess
import sys


_NUMBER = r"(0|[1-9][0-9]*)"
_STABLE_TAG = re.compile(rf"v{_NUMBER}\.{_NUMBER}\.{_NUMBER}")
_BREAKING_HEADER = re.compile(r"^[a-z][a-z-]*(?:\([^\n()]+\))?!:")
_BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE:", re.MULTILINE)
_FEATURE_HEADER = re.compile(r"^feat(?:\([^\n()]+\))?:")


def git(*args):
    try:
        return subprocess.check_output(["git", *args], encoding="utf-8", errors="replace")
    except subprocess.CalledProcessError as error:
        sys.exit(f"Cannot calculate the next release: git {' '.join(args)} exited {error.returncode}.")


def release_baseline(tag):
    commit = git("rev-parse", "--verify", "--end-of-options", f"refs/tags/{tag}^{{commit}}").strip()
    history = set(git("rev-list", "--first-parent", "HEAD", "--").splitlines())
    if commit in history:
        return commit

    # Manual releases may put their version bump on a commit reachable only by the tag.
    _, *parents = git("rev-list", "--parents", "-n", "1", commit, "--").split()
    if len(parents) == 1 and parents[0] in history:
        changed = git(
            "diff-tree", "-r", "--name-only", "--no-renames", "--ignore-submodules=none", "-z",
            parents[0], commit, "--",
        )
        if changed == "kura/__version__.py\0":
            return parents[0]

    sys.exit(f"Published tag {tag} is off HEAD's first-parent history and is not a version-only child of it.")


def next_release(published_tags):
    latest = max(
        (tuple(map(int, match.groups())) for line in published_tags
         if (match := _STABLE_TAG.fullmatch(line.rstrip("\n")))),
        default=None,
    )
    if latest is None:
        return "v0.1.0"

    major, minor, patch = latest
    tag = f"v{major}.{minor}.{patch}"
    baseline = release_baseline(tag)
    log = git("log", "--first-parent", "--no-show-signature", "--encoding=UTF-8", "-z", "--format=%B", f"{baseline}..HEAD", "--")
    if not log:
        sys.exit(f"No new first-parent commits since published tag {tag}.")

    messages = log.split("\0")
    if any(_BREAKING_HEADER.match(message) or _BREAKING_FOOTER.search(message) for message in messages):
        return f"v{major + 1}.0.0"
    if any(_FEATURE_HEADER.match(message) for message in messages):
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


if __name__ == "__main__":
    print(next_release(sys.stdin))
