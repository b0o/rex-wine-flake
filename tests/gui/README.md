# GUI tests

These run the real Rex for Windows under rex-wine, in a headless
[sway](https://swaywm.org) with a private Rex server, and use it as a person
would: with a mouse and a keyboard. CI's `gui` job runs them on pushes to
`main` and pull requests, unless they only change files that can't affect the
app, such as docs (the `changes` job in `ci.yml`). So each new build the
`update` workflow pins is tested before it's merged.

```sh
nix run .#gui-test                              # all of them
nix run .#gui-test -- -k drag                   # those with "drag" in the name
nix run .#gui-test -- --screenshots shots       # save each test's last screen
nix run .#gui-test -- --keep --gpu              # keep the logs; use the GPU
```

The pinned build must be in the Nix store (`nix run .#fetch-app`). Other
arguments go to [pytest](https://docs.pytest.org). They need no display or
GPU: rendering is in software (llvmpipe) unless you pass `--gpu`. They don't
touch your own Rex, server, Wine prefix, compositor or clipboard: everything
is in a scratch directory, and only processes started by the run are stopped.

## Adding a test

Add a function to [`test_app.py`](test_app.py). The first line of its
docstring is its title in the pull request's comment.

```python
def test_new_tab(session: Session) -> None:
    """Opens a tab"""
    second = session.new_tab()
    session.expect_layout([session.first], [second])
```

- `session` is a new Rex session, open in the app; `app` is the app itself,
  shared by all tests ([`harness.py`](harness.py)).
- `app.elements()` lists what the app shows, with names, labels and
  positions, from its `client.debug.ui_tree` action. Find things to click
  there instead of writing down coordinates.
- `app.input` is the mouse and keyboard, and `app.do("pane.split.right")` runs
  an action (`rex actions` lists them).
- Wait for a result with `wait_for`, not for a time: CI is slower than your
  machine.
- Check pixels only for what nothing else can tell, such as whether colors
  and text are drawn. Don't compare with saved pictures of the app: they'd
  be Superlogical's, and would change with every build.

For a bug, first write the test and see it fail.

## In CI

The `gui-comment` job shows the results and screenshots in a comment on the
pull request. The images are in `refs/screenshots/pr-<number>`, which clones
don't fetch; delete one with
`git push origin :refs/screenshots/pr-<number>`. Pull requests from forks
don't get the feed's secrets, so these tests are skipped there.

Never print or upload the app's log (`app.log`): it may name the private
update feed. To see it, run the test locally with `--keep`.

The server is pinned in [`pkgs/rex-server`](../../pkgs/rex-server/default.nix),
from Superlogical's
[public packages](https://www.superlogical.com/rex/docs/linux/installation).
Update it by hand, for example when a test needs a newer server.
