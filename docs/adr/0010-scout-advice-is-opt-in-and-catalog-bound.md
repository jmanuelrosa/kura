# Scout advice is opt-in and catalog-bound

Tags capture what files say, not what a project is for, so some useful artifacts are never matched.
`scout --advise` asks an installed harness (`claude -p` or `pi --print`) which of the remaining candidates fit.

The advice is a guess with a citation, and these bounds keep it at that:

- Kura composes the context: detected tags, file paths, the start of the README, and candidate names, tags and descriptions. The agent runs with no tools, in an empty temporary directory, with project instructions, skills and extensions off, so it reads only what it is given and touches nothing.
- Only candidates gated in by the same rule as the report survive, and only with a path that exists inside the project. The README is untrusted text, so a repository asking for a recommendation can at most pick from what the catalog already holds.
- Picks print in their own section with their own install line. `--add` installs the rules' strong tier only, so an agent's answer never changes the project without a human typing the command.
- The agent's prose is stripped of control characters before it reaches the terminal.

It is opt-in because each run costs a model call, sends project metadata to the harness's provider, and varies between runs.
When the agent cannot run or its answer is unusable, the deterministic report still prints and the command returns a dedicated exit code, `ADVISOR_FAILED`, rather than `OK`, since a script that asked for advice and silently got none would be reading a plausible empty answer.

Letting the agent explore the project with read tools was rejected: it costs more, is harder to bound, and widens what an injected README could steer.
Embedding a provider SDK or calling an API directly was rejected because kura is stdlib-only and the harnesses already hold the user's credentials and model choice.
