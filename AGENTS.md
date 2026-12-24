# Instructions for AI agents

Read [CONTRIBUTING.md](CONTRIBUTING.md) and follow it. The rules that matter
most:

- Never write Rex for Windows' download links, its update feed's address,
  their host names, the feed's file name or the update key anywhere in the
  repository, in commit messages, or in pull requests and comments. If you
  find one, report it instead of quoting it. This applies while Rex for
  Windows is in a private beta; see [ROADMAP.md](ROADMAP.md#lifespan).
- Never redistribute Superlogical's software or other intellectual property:
  don't add `rexapp.exe`, anything built from it, or Superlogical's files,
  text or images to a commit, cache or artifact. This always applies; the only
  exception is the GUI tests' screenshots, in CI.
- Run `nix fmt .` and `nix flake check` after changes.
- Don't rebuild all of Wine; only `win32u.so`, `winewayland.so` and `dwrite`
  are patched.
- Use conventional commits. Don't commit, push or open pull requests unless
  asked.
