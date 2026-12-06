# Scout signals live in the catalog

`scout` maps project evidence to registry group tags.
The mapping used to be hardcoded in `fingerprint.py` and read only `package.json`, the Swift markers and `src-tauri/`, on the reasoning that other manifests implied nothing installable.
That stopped being true as catalogs grew cloud, infrastructure, AI and security shelves: in one real catalog, 27 skill tags carried by hundreds of skills could never be observed, so `scout` could not recommend them in any project.

The rules are now data with one schema.
Kura ships `fingerprint.DEFAULTS`, equivalent to the old tables, and a catalog may add `signals.json` at its root to extend it, or replace it with `"defaults": false`.
A rule names tags and one matcher: declared dependencies (npm, PyPI, Go, Cargo), file globs, a regex over file contents, or whole words in prose.
Kura owns evaluation only: manifest parsers, one bounded walk, and validation.

The gate rules that were test assertions over kura's own tables are now load-time checks over the merged set, because a catalog author can break them too: a gate no rule emits directly hides every artifact carrying it, and an implied gate does nothing.
An invalid or unparsable `signals.json` refuses with `DRIFT` instead of falling back to the defaults, following the rule that a refusal beats a plausible empty answer.
An absent `signals.json` is not an error, since the defaults are what every catalog had before.

Keeping the mapping in kura was rejected because the tags are the catalog's vocabulary: each new shelf would wait for a kura release, and kura would encode one catalog's taxonomy for every user.
Asking a model to tag the project instead was rejected as the primary mechanism because its answers cannot be tested or reproduced; [0010](0010-scout-advice-is-opt-in-and-catalog-bound.md) adds one as an opt-in second opinion.
