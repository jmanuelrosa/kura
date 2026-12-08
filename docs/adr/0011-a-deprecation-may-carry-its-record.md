# A deprecation may carry its record

Supersedes the shape chosen in [0008](0008-deprecation-lives-on-the-registry-row.md); everything else there still holds.

A registry row's `deprecated` may be `true`, `false`, or an object with any of `since` (an ISO date), `replaced_by` (catalog names) and `reason`.
An object means deprecated, so every rule 0008 attaches to the flag applies to it unchanged: the artifact stays installable, `list` marks it, `add` and `sync` warn on stderr, and `doctor` notes it without changing the exit code.

0008 rejected the object and pointed the context at the row's free-form `note`.
A catalog then shipped the object anyway, because the record is what a reader of a warning needs: an artifact that is deprecated with no successor named sends the reader to the registry file to find out what to use instead.
`note` cannot carry that, since kura ignores it, so the warning could never say what replaces the artifact.
Refusing the whole catalog over it turned an advisory field into a hard failure for every command, which is the outcome 0008 meant to avoid.

`add`, `sync` and `doctor` append the record to their message, as `(since <date>, replaced by <names>: <reason>)` with only the parts the row holds.
`list --json` keeps `deprecated` a boolean, so a script reading it is unaffected.
A value that is neither a boolean nor an object of those keys with well-formed values still refuses the catalog.
`replaced_by` is not checked against the catalog: a successor may live in another catalog, or be a bundle skill that is not a registry row.
