# Releasing

## Manual GitHub release

Open **Actions > Release > Run workflow** and select the repository's default branch. There is no version input.
Only repository admins may proceed: the workflow checks both the original actor and the actor requesting a re-run before the job with write permission starts.
GitHub may show the Run workflow button to other users with write access, but their runs fail the admin check without creating a commit, tag, or release.

The first stable release is `v0.1.0`. After that, the workflow calculates the next version from the first-parent commits since the highest published stable tag, ignoring drafts and prereleases.
A breaking commit (`!` in the Conventional Commit header, or a `BREAKING CHANGE:` or `BREAKING-CHANGE:` footer) bumps the major version. Otherwise, a `feat:` or `feat(scope):` bumps the minor version. All other changes bump the patch version.
If the previous tag points to a version-only child of a first-parent commit, its parent is the baseline.
The workflow refuses any other off-history tag, or a release with no new commits.

The workflow runs the tests in a separate job without write permission, installing the hash-pinned `requirements-test.txt`, so no third-party package runs where the asset is built.
The release job then updates `kura/__version__.py` in its checkout, verifies two identical builds, smoke-tests the isolated executable with and without a catalog, and records a build provenance attestation for `kura`.
After the checks pass, it commits only the version file if it changed, pushes the version tag, and publishes `kura` and `kura.sha256` with generated notes in the same run.
The version commit belongs only to the release tag: the default branch is not pushed or changed, so its PR and signature protections remain intact.
Publishing to GitHub uses only `GITHUB_TOKEN` and happens in the same run because a tag pushed with that token does not trigger another workflow.
A separate job proposes the Homebrew formula update after publication.
An existing tag is refused rather than moved or reused.
If publication fails after the tag is pushed, recover by publishing that existing tag's verified assets instead of starting another release.

The workflow must be merged into the default branch before the manual trigger is available.
Only committed changes from the selected default-branch revision are released; local changes are not included.
Update the installer's pinned tag and checksum together after publication.
To bump the test dependencies, edit `requirements-test.in` and run `make requirements`.

## Local verification and tag-triggered releases

For a manually prepared tag, set `kura/__version__.py` to the matching semver without `v`.
`kura --version` prints that string; the SHA-256 checksum identifies the exact asset bytes for installers and automation.
The existing tag-push trigger remains supported and also requires an admin actor, including on re-runs.
A tag push publishes the GitHub release only. Use the manual workflow for automatic Homebrew updates.

1. `make test`. The suite reads only `tests/fixtures/catalog/`, so it needs no
   machine state and no network.
2. `make checksum`. This builds `dist/kura` and prints its checksum. Run it
   twice: the build is deterministic, so two runs of the same source must print the
   same digest. If they differ, the asset has stopped being identifiable and the
   cause is a bug in `build.py`, not something to work around.
3. Verify the asset in isolation, since the point of it is that it needs nothing
   beside it:

   ```sh
   tmp=$(mktemp -d) && mkdir -p "$tmp/home/.config/kura" "$tmp/empty-home" && cp dist/kura "$tmp/"
   ln -s "$PWD/tests/fixtures/catalog" "$tmp/home/.config/kura/catalog"
   env -i PATH=/usr/bin:/bin HOME="$tmp/home" "$tmp/kura" list --type skill
   env -i PATH=/usr/bin:/bin HOME="$tmp/empty-home" "$tmp/kura" list --type skill
   ```

   The first must print the skill listing.
   The second must refuse and name `~/.config/kura/catalog`, because a machine with no catalog has nothing to manage and silence there would look like an empty catalog.
4. After approval, create and push a `v<major>.<minor>.<patch>` tag. The release
   workflow validates the tag, repeats the tests and deterministic build, smoke-tests
   the asset, and publishes `kura` and `kura.sha256` to the corresponding GitHub
   Release with generated notes. Do not reuse or move a published release tag.
   If that GitHub Release already has both assets, publish is a no-op so a re-run does not fail or replace assets.
5. Update the installer that pins it: the release tag and the checksum change
   together, and rolling back is the same edit in reverse.

## Homebrew tap

The formula at https://github.com/jmanuelrosa/homebrew-tap installs the existing `kura` zipapp unchanged and supplies its Python interpreter.
For the latest published `vMAJOR.MINOR.PATCH` release from a manual run, the Homebrew job opens a tap PR that pins the download URL and the SHA-256 digest GitHub reports for the uploaded `kura` asset.
Merge that PR to make the new version available through Homebrew.

One-time setup: merge the initial `Formula/kura.rb` into the tap before enabling release automation.
In Kura, restrict the `homebrew-tap` Actions environment to the default branch and set `TAP_APP_CLIENT_ID` as an environment variable and `TAP_APP_PRIVATE_KEY` as an environment secret.
Use the tap publisher GitHub App, as in Triage and Zzzap, installed only on `jmanuelrosa/homebrew-tap` with Contents and Pull requests write access.

If the Homebrew job fails after GitHub publication, fix the cause and re-run only the failed jobs. Starting a new release will not retry the tap update for the published version.
For recovery or a tag-push release, open a tap PR updating the formula's URL and SHA-256 together from the published release. Never move a tag or replace its assets to fix a formula.

Rollback restores the command, not user state.
`~/.claude`, a project's `.claude/`, and its `kura.json` are all left as they were, so a release that changed the shape of anything it writes needs its own note here.
