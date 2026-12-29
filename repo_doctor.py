#!/usr/bin/env python3
"""Repo Doctor — audit a GitHub user's public repos. Stdlib only, no token."""
import argparse, json, sys, urllib.request, urllib.error
from datetime import datetime, timezone

API = "https://api.github.com"

def fetch(url):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "repo-doctor-cli",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None
    except urllib.error.URLError as e:
        print(f"Network error: {e.reason}", file=sys.stderr); sys.exit(2)

def list_repos(user):
    repos, page = [], 1
    while True:
        status, data = fetch(f"{API}/users/{user}/repos?per_page=100&page={page}&type=owner&sort=updated")
        if status == 404:
            print(f"User '{user}' not found.", file=sys.stderr); sys.exit(1)
        if status == 403:
            print("GitHub API rate limit hit (60/hr unauthenticated). Try again later.", file=sys.stderr); sys.exit(1)
        if status != 200 or not isinstance(data, list):
            print(f"GitHub API error: HTTP {status}", file=sys.stderr); sys.exit(1)
        repos += data
        if len(data) < 100: break
        page += 1
    return repos

def has_readme(user, repo):
    status, _ = fetch(f"{API}/repos/{user}/{repo}/readme")
    return status == 200

def audit(user, stale_days=180, include_forks=False, skip_readme=False):
    now = datetime.now(timezone.utc)
    results = []
    for r in list_repos(user):
        if r.get("fork") and not include_forks:
            continue
        issues = []
        if r.get("size", 0) == 0:
            issues.append("empty repo (no code)")
        if not (r.get("description") or "").strip():
            issues.append("missing description")
        if not (r.get("homepage") or "").strip():
            issues.append("missing homepage/live link")
        if not r.get("topics"):
            issues.append("missing topics")
        if not skip_readme and r.get("size", 0) > 0 and not has_readme(user, r["name"]):
            issues.append("missing README")
        pushed = r.get("pushed_at")
        age = None
        if pushed:
            dt = datetime.strptime(pushed, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            age = (now - dt).days
            if age > stale_days:
                issues.append(f"stale (no push in {age} days)")
        results.append({
            "name": r["name"], "url": r["html_url"], "language": r.get("language"),
            "stars": r.get("stargazers_count", 0), "size_kb": r.get("size", 0),
            "pushed_at": pushed, "days_since_push": age, "issues": issues,
            "healthy": not issues,
        })
    return results

def main(argv=None):
    p = argparse.ArgumentParser(prog="repo-doctor", description="Audit a GitHub user's public repos.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="Check all public repos of a user")
    c.add_argument("username")
    c.add_argument("--json", action="store_true", help="Output JSON")
    c.add_argument("--stale-days", type=int, default=180)
    c.add_argument("--include-forks", action="store_true")
    c.add_argument("--skip-readme", action="store_true", help="Skip README check (saves API calls)")
    a = p.parse_args(argv)

    results = audit(a.username, a.stale_days, a.include_forks, a.skip_readme)
    healthy = sum(1 for r in results if r["healthy"])
    summary = {"user": a.username, "total": len(results), "healthy": healthy,
               "with_issues": len(results) - healthy}
    if a.json:
        print(json.dumps({"summary": summary, "repos": results}, indent=2))
        return 0
    print(f"\n🩺 Repo Doctor — {a.username}: {len(results)} repos, "
          f"{healthy} healthy, {len(results)-healthy} with issues\n")
    for r in sorted(results, key=lambda x: (x["healthy"], x["name"].lower())):
        if r["healthy"]:
            print(f"  ✅ {r['name']}")
        else:
            print(f"  ⚠️  {r['name']}")
            for i in r["issues"]:
                print(f"       - {i}")
    print()
    return 0

if __name__ == "__main__":
    sys.exit(main())
