"""Merge the open build-update pull request once it's safe to.

Run by .github/workflows/automerge.yml with the workflow's own token, which
the main branch's ruleset still applies to. It merges the pull request from
the update/rex-wine-app branch only if all of these hold, reading everything
from the GitHub API and nothing from the pull request's checkout:

- it was opened by the repository's owner (the update workflow's token),
  from this repository, against the default branch, and isn't a draft;
- its title is the update workflow's, for the build it pins;
- it changes only pkgs/rex-wine-app/sources.json, and the new file has the
  expected keys and formats, the same channel, a newer build and a server
  that isn't older than on the default branch;
- the ci workflow's check and app jobs passed on its head commit;
- Copilot approved its head commit, and no review requests changes.

It merges with the head commit's SHA, so a push after the checks can't be
merged unchecked. Anything else, it leaves the pull request for a person.

    GITHUB_TOKEN       the workflow's token
    GITHUB_REPOSITORY  owner/name
    EXPECTED_AUTHOR    who opens update pull requests
"""

import base64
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
KEYS = {"channel", "build", "version", "server", "hash", "signature", "feedTag"}
REQUIRED_CHECKS = {"check", "app"}
GITHUB_ACTIONS_APP = 15368
COPILOT = {"copilot-pull-request-reviewer[bot]", "Copilot"}

VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,39}")
HASH = re.compile(r"sha256-[A-Za-z0-9+/]{43}=")
SIGNATURE = re.compile(r"[A-Za-z0-9+/]{86}==")
FEED_TAG = re.compile(r"[0-9a-f]{64}")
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


def sources_at(repo: str, ref: str) -> dict:
    path = f"/repos/{repo}/contents/{SOURCES}?ref={urllib.parse.quote(ref)}"
    content = api("GET", path)
    try:
        value = json.loads(base64.b64decode(content["content"]))
    except (KeyError, TypeError, ValueError):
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


def check_sources(new: dict, old: dict) -> int:
    """Check the new sources.json against the default branch's; its build."""
    if set(new) != KEYS:
        skip(f"{SOURCES} has unexpected keys")
    if new["channel"] != old.get("channel"):
        skip("the channel changed")
    build = new["build"]
    if not isinstance(build, int) or isinstance(build, bool) or build <= old.get("build", 0):
        skip("the build isn't newer than the pinned one")
    for key, pattern in (
        ("version", VERSION),
        ("server", VERSION),
        ("hash", HASH),
        ("signature", SIGNATURE),
        ("feedTag", FEED_TAG),
    ):
        if not isinstance(new[key], str) or not pattern.fullmatch(new[key]):
            skip(f"{key} is malformed")
    if new["hash"] == old.get("hash"):
        skip("the hash didn't change")
    if semver(new["server"]) < semver(old.get("server", "0.0.0")):
        skip("the minimum server is older than the pinned one's")
    return build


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

    files = api("GET", f"/repos/{repo}/pulls/{number}/files?per_page=100")
    if [(f["filename"], f["status"]) for f in files] != [(SOURCES, "modified")]:
        skip(f"it changes more than {SOURCES}")

    build = check_sources(sources_at(repo, head), sources_at(repo, default_branch))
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
    try:
        api("DELETE", f"/repos/{repo}/git/refs/heads/{BRANCH}")
    except SystemExit:
        print(f"couldn't delete {BRANCH}; the next update replaces it")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        fail(f"unexpected error ({type(error).__name__})")
