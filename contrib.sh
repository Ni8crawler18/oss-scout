#!/usr/bin/env bash
# contrib.sh — Fork/clone/branch/PR helper for OSS contributions
#
# Usage:
#   ./contrib.sh start <org/repo> <issue-number>   — fork, clone, create branch
#   ./contrib.sh pr <org/repo>                      — push branch, open draft PR
#   ./contrib.sh status                             — show active branches

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPOS_DIR="$SCRIPT_DIR/repos"
TRACKER="$SCRIPT_DIR/tracker.json"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${CYAN}[info]${NC} $*"; }
ok()    { echo -e "${GREEN}[ok]${NC} $*"; }
warn()  { echo -e "${YELLOW}[warn]${NC} $*"; }
err()   { echo -e "${RED}[error]${NC} $*" >&2; }

usage() {
    cat <<EOF
Usage:
  $(basename "$0") start <org/repo> <issue-number>
  $(basename "$0") pr <org/repo>
  $(basename "$0") status

Commands:
  start   Fork (if needed), clone, and create a feature branch for an issue
  pr      Push current branch and open a draft PR
  status  List active branches across all cloned repos
EOF
    exit 1
}

# Ensure repos directory exists
mkdir -p "$REPOS_DIR"

# Update tracker.json — claimed or pr entry
tracker_update() {
    local section="$1"  # "claimed" or "prs"
    local repo_key="$2"
    local value="$3"

    if ! command -v python3 &>/dev/null; then
        warn "python3 not found, skipping tracker update"
        return
    fi

    python3 -c "
import json, sys
path = '$TRACKER'
with open(path) as f:
    data = json.load(f)
section = data.setdefault('$section', {})
entries = section.setdefault('$repo_key', [])
val = $value
if val not in entries:
    entries.append(val)
with open(path, 'w') as f:
    json.dump(data, f, indent=2)
"
}

cmd_start() {
    if [[ $# -lt 2 ]]; then
        err "Usage: $(basename "$0") start <org/repo> <issue-number>"
        exit 1
    fi

    local full_repo="$1"
    local issue_num="$2"
    local org="${full_repo%%/*}"
    local repo="${full_repo##*/}"
    local clone_dir="$REPOS_DIR/$repo"

    info "Starting contribution for $full_repo #$issue_num"

    # Get issue title for branch name
    local issue_title
    issue_title=$(gh issue view "$issue_num" --repo "$full_repo" --json title -q '.title' 2>/dev/null || echo "fix")
    # Sanitize title for branch name: lowercase, replace non-alphanum with dash, truncate
    local slug
    slug=$(echo "$issue_title" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]/-/g' | sed 's/--*/-/g' | sed 's/^-//;s/-$//' | cut -c1-40)
    local branch="fix/${issue_num}-${slug}"

    # Fork if needed
    info "Ensuring fork exists..."
    gh repo fork "$full_repo" --clone=false 2>/dev/null || true

    # Clone if not already cloned
    if [[ -d "$clone_dir/.git" ]]; then
        info "Repo already cloned at $clone_dir"
        cd "$clone_dir"
        git fetch --all --quiet
    else
        info "Cloning fork..."
        local gh_user
        gh_user=$(gh api user -q '.login')
        gh repo clone "$gh_user/$repo" "$clone_dir" -- --quiet
        cd "$clone_dir"

        # Add upstream remote
        git remote add upstream "https://github.com/$full_repo.git" 2>/dev/null || true
        git fetch upstream --quiet
    fi

    # Create branch from upstream main/master
    local default_branch
    default_branch=$(git remote show upstream 2>/dev/null | grep 'HEAD branch' | awk '{print $NF}')
    if [[ -z "$default_branch" ]]; then
        default_branch="main"
    fi

    info "Creating branch $branch from upstream/$default_branch"
    git checkout -B "$branch" "upstream/$default_branch" --quiet

    ok "Ready to work on $full_repo #$issue_num"
    ok "Branch: $branch"
    ok "Directory: $clone_dir"

    # Update tracker
    tracker_update "claimed" "$full_repo" "$issue_num"
}

cmd_pr() {
    if [[ $# -lt 1 ]]; then
        err "Usage: $(basename "$0") pr <org/repo>"
        exit 1
    fi

    local full_repo="$1"
    local repo="${full_repo##*/}"
    local clone_dir="$REPOS_DIR/$repo"

    if [[ ! -d "$clone_dir/.git" ]]; then
        err "No clone found at $clone_dir"
        exit 1
    fi

    cd "$clone_dir"

    local branch
    branch=$(git branch --show-current)
    if [[ "$branch" == "main" || "$branch" == "master" ]]; then
        err "You're on $branch — switch to a feature branch first"
        exit 1
    fi

    info "Pushing branch $branch..."
    git push origin "$branch" --set-upstream

    # Extract issue number from branch name (fix/123-description)
    local issue_num
    issue_num=$(echo "$branch" | grep -oP '(?<=fix/)\d+' || echo "")

    local body="## Summary\n\nContribution for $full_repo"
    if [[ -n "$issue_num" ]]; then
        body="$body\n\nCloses #$issue_num"
    fi
    body="$body\n\n## Changes\n\n- TODO: describe changes\n\n## Test plan\n\n- [ ] Tests pass\n- [ ] Manual verification"

    info "Creating draft PR..."
    local pr_url
    pr_url=$(gh pr create \
        --repo "$full_repo" \
        --head "$(gh api user -q '.login'):$branch" \
        --title "fix: $branch" \
        --body "$(echo -e "$body")" \
        --draft)

    ok "Draft PR created: $pr_url"

    # Update tracker
    if [[ -n "$issue_num" ]]; then
        tracker_update "prs" "$full_repo" "\"$pr_url\""
    fi
}

cmd_status() {
    info "Active branches across cloned repos:\n"

    local found=0
    for repo_dir in "$REPOS_DIR"/*/; do
        [[ -d "$repo_dir/.git" ]] || continue
        found=1
        local repo_name
        repo_name=$(basename "$repo_dir")
        local branch
        branch=$(git -C "$repo_dir" branch --show-current 2>/dev/null || echo "unknown")
        local status
        status=$(git -C "$repo_dir" status --porcelain 2>/dev/null | wc -l)

        echo -e "  ${CYAN}$repo_name${NC}"
        echo -e "    Branch: $branch"
        if [[ "$status" -gt 0 ]]; then
            echo -e "    Changes: ${YELLOW}${status} uncommitted${NC}"
        else
            echo -e "    Changes: ${GREEN}clean${NC}"
        fi
        echo ""
    done

    if [[ "$found" -eq 0 ]]; then
        warn "No cloned repos found in $REPOS_DIR"
    fi

    # Show tracker summary
    if [[ -f "$TRACKER" ]]; then
        echo -e "\n${CYAN}Tracker summary:${NC}"
        python3 -c "
import json
with open('$TRACKER') as f:
    data = json.load(f)
claimed = data.get('claimed', {})
prs = data.get('prs', {})
total_claimed = sum(len(v) for v in claimed.values())
total_prs = sum(len(v) for v in prs.values())
print(f'  Claimed issues: {total_claimed}')
print(f'  Submitted PRs:  {total_prs}')
for repo, issues in claimed.items():
    print(f'    {repo}: issues {issues}')
for repo, urls in prs.items():
    for url in urls:
        print(f'    PR: {url}')
" 2>/dev/null || true
    fi
}

# Main dispatch
case "${1:-}" in
    start)  shift; cmd_start "$@" ;;
    pr)     shift; cmd_pr "$@" ;;
    status) cmd_status ;;
    *)      usage ;;
esac
