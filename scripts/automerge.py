"""Merge the open build-update pull request once it's safe to.

Run by .github/workflows/automerge.yml with the workflow's own token, which
the main branch's ruleset still applies to. It merges the pull request from
the update/rex-wine-app branch only if all of these hold, reading everything
from the GitHub API and nothing from the pull request's checkout:

- it was opened by the repository's owner (the update workflow's token),
  from this repository, against the default branch, and isn't a draft;
- it's up to date with the default branch (if not, it starts the update
  workflow, which rebuilds the pull request on top of it);
- its title is the update workflow's, for the build it pins;
- it changes only pkgs/rex-wine-app/sources.json and the README's badge,
  .github/badges/rex-wine-app.json; the new sources.json has the expected
  keys and formats, the same channel, a newer build, a Rex release (server)
  and a release date that aren't older than on the default branch, and the
  badge says
  exactly what update.py writes for it;
- the ci workflow's check, app and gui jobs passed on its head commit;
- Copilot approved its head commit, and no review requests changes.

It merges with the head commit's SHA, so a push after the checks can't be
merged unchecked, then starts the ci workflow on the merged commit. Anything
else, it leaves the pull request for a person.

    GITHUB_TOKEN       the workflow's token
    GITHUB_REPOSITORY  owner/name
    EXPECTED_AUTHOR    who opens update pull requests
"""

import base64
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, NoReturn

API = "https://api.github.com"
BRANCH = "update/rex-wine-app"
SOURCES = "pkgs/rex-wine-app/sources.json"
BADGE = ".github/badges/rex-wine-app.json"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# A build's fields; the pinned build's are at the top level, after "channel",
# and every other known build's are in "history".
ENTRY_KEYS = {
    "build",
    "version",
    "server",
    "hash",
    "signature",
    "feedTag",
    "fullVersion",
    "released",
}
KEYS = {"channel", "history"} | ENTRY_KEYS
REQUIRED_CHECKS = {"check", "app", "gui"}
GITHUB_ACTIONS_APP = 15368
COPILOT = {"copilot-pull-request-reviewer[bot]", "Copilot"}

VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,39}")
HASH = re.compile(r"sha256-[A-Za-z0-9+/]{43}=")
SIGNATURE = re.compile(r"[A-Za-z0-9+/]{86}==")
FEED_TAG = re.compile(r"[0-9a-f]{64}")
RELEASED = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?")


def fail(message: str) -> NoReturn:
    print(f"automerge: {message}", file=sys.stderr)
    sys.exit(1)


def skip(message: str) -> NoReturn:
    """Leave the pull request as it is; not an error."""
    print(f"not merging: {message}")
    sys.exit(0)


def api(method: str, path: str, body: dict | None = None) -> Any:
    request = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except urllib.error.HTTPError as error:
        fail(f"{method} {path.split('?')[0]}: HTTP {error.code}")
    return json.loads(data) if data else None


def file_at(repo: str, path: str, ref: str) -> str:
    content = api("GET", f"/repos/{repo}/contents/{path}?ref={urllib.parse.quote(ref)}")
    try:
        return base64.b64decode(content["content"]).decode()
    except (KeyError, TypeError, ValueError):
        skip(f"couldn't read {path} at {ref[:12]}")


def sources_at(repo: str, ref: str) -> dict:
    try:
        value = json.loads(file_at(repo, SOURCES, ref))
    except ValueError:
        skip(f"{SOURCES} at {ref[:12]} isn't valid JSON")
    if not isinstance(value, dict):
        skip(f"{SOURCES} at {ref[:12]} isn't a JSON object")
    return value


def semver(version: str) -> tuple:
    """A key that sorts release versions by semver precedence."""
    match = SEMVER.fullmatch(version)
    if not match:
        skip(f"{version!r} isn't a release version")
    major, minor, patch, pre = match.groups()
    core = (int(major), int(minor), int(patch))
    if pre is None:
        # A release sorts after its prereleases.
        return (core, 1, ())
    ids = tuple((0, int(i), "") if i.isdecimal() else (1, 0, i) for i in pre.split("."))
    return (core, 0, ids)


def check_entry(entry: object) -> dict:
    """Check one build's fields; the entry."""
    if not isinstance(entry, dict) or set(entry) != ENTRY_KEYS:
        skip("a build has unexpected keys")
    build = entry["build"]
    if not isinstance(build, int) or isinstance(build, bool) or not 0 < build < 10**9:
        skip("a build number is malformed")
    for key, pattern in (
        ("version", VERSION),
        ("server", VERSION),
        ("hash", HASH),
        ("signature", SIGNATURE),
        ("feedTag", FEED_TAG),
        ("fullVersion", VERSION),
        ("released", RELEASED),
    ):
        if not isinstance(entry[key], str) or not pattern.fullmatch(entry[key]):
            skip(f"build {build}'s {key} is malformed")
    full = entry["fullVersion"]
    if full != entry["version"] and not full.startswith(entry["version"] + "-"):
        skip(f"build {build}'s fullVersion doesn't start with its version")
    semver(entry["server"])
    try:
        released = datetime.datetime.strptime(entry["released"], "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        skip(f"build {build}'s release date isn't a date")
    if released > datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1):
        skip(f"build {build}'s release date is in the future")
    return entry


def known_builds(sources: dict) -> dict[int, dict]:
    """Every build a sources.json records, by build number."""
    history = sources.get("history", [])
    known = {e["build"]: e for e in history if isinstance(e, dict) and "build" in e}
    known[sources["build"]] = {k: sources[k] for k in ENTRY_KEYS if k in sources}
    return known


def check_sources(new: dict, old: dict) -> int:
    """Check the new sources.json against the default branch's; its build.

    The pull request may only add builds: every build the default branch
    records stays exactly as it is, the new pinned build is newer than the old
    one, and any other new builds come between the two.
    """
    if set(new) != KEYS:
        skip(f"{SOURCES} has unexpected keys")
    if new["channel"] != old.get("channel"):
        skip("the channel changed")
    pinned = check_entry({k: new[k] for k in ENTRY_KEYS})
    history = new["history"]
    if not isinstance(history, list):
        skip("history isn't a list")
    builds = [check_entry(e)["build"] for e in history]
    if builds != sorted(builds, reverse=True) or len(set(builds)) != len(builds):
        skip("history isn't in order, newest first, or repeats a build")
    if builds and builds[0] >= pinned["build"]:
        skip("history has a build at least as new as the pinned one")

    old_pinned = old.get("build", 0)
    if pinned["build"] <= old_pinned:
        skip("the build isn't newer than the pinned one")
    old_known = known_builds(old)
    new_known = {e["build"]: e for e in history}
    if missing := set(old_known) - set(new_known):
        skip(f"history drops builds: {', '.join(map(str, sorted(missing)))}")
    for build, entry in new_known.items():
        if build in old_known:
            if entry != old_known[build]:
                skip(f"build {build} changed")
        elif not old_pinned < build < pinned["build"]:
            skip(f"build {build} isn't between the old and the new pinned build")
    hashes = [e["hash"] for e in [pinned, *history]]
    if len(set(hashes)) != len(hashes):
        skip("two builds have the same hash")

    if semver(pinned["server"]) < semver(old.get("server", "0.0.0")):
        skip("the Rex release it was built from is older than the pinned one's")
    if "released" in old and pinned["released"] < old["released"]:
        skip("released is older than the pinned build's")
    return pinned["build"]


def badge(full_version: str, released: datetime.datetime) -> str:
    """The badge file's contents. Keep in sync with scripts/update.py."""
    month = MONTHS[released.month - 1]
    message = f"{full_version} ({month} {released.day})"
    value = {"schemaVersion": 1, "label": "Rex Windows client", "message": message, "color": "blue"}
    return json.dumps(value, indent=2) + "\n"


def main() -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    owner = repo.split("/")[0]
    author = os.environ.get("EXPECTED_AUTHOR") or owner

    pulls = api("GET", f"/repos/{repo}/pulls?state=open&head={owner}:{BRANCH}")
    if not pulls:
        skip("no open update pull request")
    if len(pulls) != 1:
        skip("more than one open update pull request")
    number = pulls[0]["number"]
    # Fetch it again for the fields the list leaves out.
    pr = api("GET", f"/repos/{repo}/pulls/{number}")
    head = pr["head"]["sha"]
    base = pr["base"]["ref"]
    print(f"pull request #{number}, head {head[:12]}")

    default_branch = api("GET", f"/repos/{repo}")["default_branch"]
    if pr["user"]["login"] != author:
        skip(f"opened by {pr['user']['login']}, not {author}")
    if pr["head"]["repo"] is None or pr["head"]["repo"]["full_name"] != repo:
        skip("not from this repository")
    if base != default_branch:
        skip(f"not against {default_branch}")
    if pr["draft"]:
        skip("it's a draft")

    # The ruleset only merges pull requests that are up to date with the
    # default branch. This token's pushes don't start CI, so the update
    # workflow, which pushes with its own token, rebuilds the pull request.
    compare = api("GET", f"/repos/{repo}/compare/{default_branch}...{head}")
    if compare["behind_by"]:
        running = [
            run
            for status in ("queued", "in_progress")
            for run in api(
                "GET", f"/repos/{repo}/actions/workflows/update.yml/runs?status={status}"
            )["workflow_runs"]
        ]
        if not running:
            api(
                "POST",
                f"/repos/{repo}/actions/workflows/update.yml/dispatches",
                {"ref": default_branch},
            )
            skip(f"it's behind {default_branch}; started the update workflow to rebuild it")
        skip(f"it's behind {default_branch}; the update workflow is rebuilding it")

    files = api("GET", f"/repos/{repo}/pulls/{number}/files?per_page=100")
    changed = {f["filename"]: f["status"] for f in files}
    if (
        len(files) != len(changed)
        or set(changed) != {SOURCES, BADGE}
        or changed[SOURCES] != "modified"
        or changed[BADGE] not in {"modified", "added"}
    ):
        skip(f"it doesn't change just {SOURCES} and {BADGE}")

    new = sources_at(repo, head)
    build = check_sources(new, sources_at(repo, default_branch))
    released = datetime.datetime.strptime(new["released"], "%Y-%m-%dT%H:%M:%S%z")
    if file_at(repo, BADGE, head) != badge(new["fullVersion"], released):
        skip(f"{BADGE} doesn't match {SOURCES}")
    title = f"chore(app): update to build {build}"
    if pr["title"] != title:
        skip("the title doesn't match the build")

    runs = api("GET", f"/repos/{repo}/commits/{head}/check-runs?filter=latest&per_page=100")
    passed = {
        run["name"]
        for run in runs["check_runs"]
        if run["app"]["id"] == GITHUB_ACTIONS_APP and run["conclusion"] == "success"
    }
    if missing := REQUIRED_CHECKS - passed:
        skip(f"checks not passed yet: {', '.join(sorted(missing))}")

    reviews = api("GET", f"/repos/{repo}/pulls/{number}/reviews?per_page=100")
    latest: dict[str, dict] = {}
    for review in reviews:
        if review["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            latest[review["user"]["login"]] = review
    if any(r["state"] == "CHANGES_REQUESTED" for r in latest.values()):
        skip("a review requests changes")
    if not any(
        login in COPILOT
        and r["user"]["type"] == "Bot"
        and r["state"] == "APPROVED"
        and r["commit_id"] == head
        for login, r in latest.items()
    ):
        skip("Copilot hasn't approved the head commit")

    api(
        "PUT",
        f"/repos/{repo}/pulls/{number}/merge",
        {"merge_method": "squash", "sha": head, "commit_title": f"{title} (#{number})"},
    )
    print(f"merged #{number}: build {build}")
    # GitHub doesn't start workflows for this token's pushes, so start ci on
    # the merged commit, for the default branch's status and the CI badge.
    api(
        "POST",
        f"/repos/{repo}/actions/workflows/ci.yml/dispatches",
        {"ref": default_branch},
    )
    print(f"started ci on {default_branch}")
    try:
        api("DELETE", f"/repos/{repo}/git/refs/heads/{BRANCH}")
    except SystemExit:
        print(f"couldn't delete {BRANCH}; the next update replaces it")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        fail(f"unexpected error ({type(error).__name__})")
