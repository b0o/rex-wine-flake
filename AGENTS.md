# Instructions for AI agents

Read [CONTRIBUTING.md](CONTRIBUTING.md) and follow it. The rules that matter
most:

- Never write Rex for Windows' download links, its update feed's address,
  their host names, the feed's file name or the update key anywhere in the
  repository, in commit messages, or in pull requests and comments. If you
  find one, report it instead of quoting it.
- Never add `rexapp.exe`, or anything built from it, to a commit, cache or
  artifact.
- Run `nix fmt .` and `nix flake check` after changes.
- Don't rebuild all of Wine; only `win32u.so` and `winewayland.so` are
  patched.
- Use conventional commits. Don't commit, push or open pull requests unless
  asked.

These rules apply while Rex for Windows is a private alpha; see
[ROADMAP.md](ROADMAP.md#lifespan).
