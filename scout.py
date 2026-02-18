#!/usr/bin/env python3
"""
scout.py — Issue discovery engine for OSS contribution pipeline.

Fetches open issues from target repos via `gh` CLI, scores them by
contributor-friendliness, and generates a ranked daily digest.

Usage:
    python scout.py                # full scan of all repos
    python scout.py --repo ezkl    # scan repos matching 'ezkl'
    python scout.py --refresh      # ignore seen cache, show everything
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yaml"
TRACKER_PATH = ROOT / "tracker.json"
DIGEST_DIR = ROOT / "digest"


def load_config():
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def load_tracker():
    if TRACKER_PATH.exists():
        with open(TRACKER_PATH) as f:
            return json.load(f)
    return {"seen": {}, "claimed": {}, "prs": {}}


def save_tracker(tracker):
    with open(TRACKER_PATH, "w") as f:
        json.dump(tracker, f, indent=2)


def gh_fetch_issues(org, name, label=None, since=None, limit=100):
    """Fetch issues from a repo using gh CLI."""
    repo = f"{org}/{name}"
    cmd = [
        "gh", "issue", "list",
        "--repo", repo,
        "--state", "open",
        "--json", "number,title,labels,comments,assignees,createdAt,updatedAt,url,body",
        "--limit", str(limit),
    ]
    if label:
        cmd += ["--label", label]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            print(f"  [warn] gh failed for {repo} (label={label}): {result.stderr.strip()}", file=sys.stderr)
            return []
        return json.loads(result.stdout) if result.stdout.strip() else []
    except subprocess.TimeoutExpired:
        print(f"  [warn] timeout fetching {repo}", file=sys.stderr)
        return []
    except json.JSONDecodeError:
        print(f"  [warn] bad JSON from gh for {repo}", file=sys.stderr)
        return []


def fetch_repo_issues(org, name, config):
    """Fetch all relevant issues for a single repo."""
    labels = config.get("labels", [])
    recent_days = config.get("recent_window_days", 14)
    since_date = (datetime.now(timezone.utc) - timedelta(days=recent_days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    seen_numbers = set()
    all_issues = []

    # Fetch issues by each target label
    for label in labels:
        issues = gh_fetch_issues(org, name, label=label)
        for issue in issues:
            if issue["number"] not in seen_numbers:
                seen_numbers.add(issue["number"])
                all_issues.append(issue)

    # Fetch recently updated issues (no label filter)
    recent = gh_fetch_issues(org, name, limit=80)
    for issue in recent:
        if issue["number"] in seen_numbers:
            continue
        updated = issue.get("updatedAt", "")
        if updated >= since_date:
            seen_numbers.add(issue["number"])
            all_issues.append(issue)

    return all_issues


def score_issue(issue, config):
    """Score an issue by contributor-friendliness."""
    score = 0
    reasons = []

    target_labels = {l.lower() for l in config.get("labels", [])}
    issue_labels = [l.get("name", "").lower() for l in issue.get("labels", [])]

    # Contributor-friendly label
    if any(l in target_labels for l in issue_labels):
        score += 3
        reasons.append("contributor-label")

    # Keyword matches
    keywords = config.get("keywords", [])
    text = (issue.get("title", "") + " " + (issue.get("body") or "")).lower()
    matched_kw = [kw for kw in keywords if kw.lower() in text]
    score += 2 * len(matched_kw)
    if matched_kw:
        reasons.append(f"kw:{','.join(matched_kw[:3])}")

    # Low comment count
    comments = issue.get("comments", [])
    comment_count = len(comments) if isinstance(comments, list) else int(comments or 0)
    if comment_count <= 2:
        score += 1
        reasons.append("low-comments")

    # No assignee
    assignees = issue.get("assignees", [])
    if not assignees:
        score += 1
        reasons.append("unassigned")

    # Recent activity
    max_age = config.get("max_issue_age_days", 60)
    updated = issue.get("updatedAt", "")
    if updated:
        try:
            updated_dt = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - updated_dt).days
            if age <= 7:
                score += 1
                reasons.append("recent")
            if age > max_age:
                score -= 5
                reasons.append("stale")
        except (ValueError, TypeError):
            pass

    return score, reasons


def filter_seen(issues, repo_key, tracker, refresh=False):
    """Remove already-seen issues unless --refresh is set."""
    if refresh:
        return issues
    seen_ids = set(tracker.get("seen", {}).get(repo_key, []))
    return [i for i in issues if i["number"] not in seen_ids]


def mark_seen(issues, repo_key, tracker):
    """Record issue IDs as seen."""
    if repo_key not in tracker["seen"]:
        tracker["seen"][repo_key] = []
    existing = set(tracker["seen"][repo_key])
    for issue in issues:
        if issue["number"] not in existing:
            tracker["seen"][repo_key].append(issue["number"])


def format_digest(ranked_by_repo, date_str):
    """Generate markdown digest."""
    lines = [
        f"# OSS Contribution Digest — {date_str}",
        "",
    ]

    total = sum(len(issues) for issues in ranked_by_repo.values())
    lines.append(f"**{total} actionable issues** across {len(ranked_by_repo)} repos.\n")

    for repo_key, issues in ranked_by_repo.items():
        if not issues:
            continue
        lines.append(f"## {repo_key}")
        lines.append("")
        for issue, score, reasons in issues:
            labels_str = ", ".join(l.get("name", "") for l in issue.get("labels", []))
            assignees = issue.get("assignees", [])
            assignee_str = ", ".join(a.get("login", "") for a in assignees) if assignees else "none"
            comments = issue.get("comments", [])
            comment_count = len(comments) if isinstance(comments, list) else int(comments or 0)

            lines.append(f"- **[#{issue['number']}]({issue['url']})** (score: {score}) — {issue['title']}")
            lines.append(f"  - Labels: `{labels_str or 'none'}` | Comments: {comment_count} | Assignee: {assignee_str}")
            if reasons:
                lines.append(f"  - Signals: {', '.join(reasons)}")
            lines.append("")
        lines.append("---\n")

    return "\n".join(lines)


def run(repo_filter=None, refresh=False):
    config = load_config()
    tracker = load_tracker()
    repos = config["repos"]

    if repo_filter:
        repos = [r for r in repos if repo_filter.lower() in r["name"].lower() or repo_filter.lower() in r["org"].lower()]
        if not repos:
            print(f"No repos match filter '{repo_filter}'")
            sys.exit(1)

    ranked_by_repo = {}

    for repo in repos:
        org, name = repo["org"], repo["name"]
        repo_key = f"{org}/{name}"
        print(f"Scanning {repo_key}...", file=sys.stderr)

        issues = fetch_repo_issues(org, name, config)
        issues = filter_seen(issues, repo_key, tracker, refresh=refresh)

        scored = []
        for issue in issues:
            s, reasons = score_issue(issue, config)
            if s >= 0:
                scored.append((issue, s, reasons))

        scored.sort(key=lambda x: x[1], reverse=True)
        ranked_by_repo[repo_key] = scored[:15]  # top 15 per repo

        mark_seen(issues, repo_key, tracker)

    date_str = datetime.now().strftime("%Y-%m-%d")
    digest = format_digest(ranked_by_repo, date_str)

    # Save digest
    DIGEST_DIR.mkdir(exist_ok=True)
    digest_path = DIGEST_DIR / f"{date_str}.md"
    with open(digest_path, "w") as f:
        f.write(digest)

    # Save tracker
    save_tracker(tracker)

    print(digest)
    print(f"\nDigest saved to {digest_path}", file=sys.stderr)
    print(f"Tracker updated at {TRACKER_PATH}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="OSS issue scout — find contribution opportunities")
    parser.add_argument("--repo", type=str, help="Filter to repos matching this string")
    parser.add_argument("--refresh", action="store_true", help="Ignore seen cache, show all issues")
    args = parser.parse_args()
    run(repo_filter=args.repo, refresh=args.refresh)


if __name__ == "__main__":
    main()
