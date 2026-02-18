# oss-scout

A daily open source contribution discovery and workflow tool for **ZKP** and **Rust ML** repositories.

Automatically surfaces actionable issues, scores them by contributor-friendliness, generates ranked daily digests, and streamlines the fork → branch → PR workflow.

## Target Repositories

| Area | Repos |
|------|-------|
| **ZKP Primitives** | `arkworks-rs/algebra`, `arkworks-rs/snark`, `arkworks-rs/groth16`, `arkworks-rs/curves`, `arkworks-rs/poly-commit`, `arkworks-rs/r1cs-std` |
| **zkVM** | `succinctlabs/sp1` |
| **ZK Inference** | `zkonduit/ezkl` |
| **Rust ML** | `huggingface/candle`, `tracel-ai/burn` |

## Prerequisites

- [GitHub CLI (`gh`)](https://cli.github.com/) — authenticated (`gh auth login`)
- Python 3.8+
- PyYAML (`pip install pyyaml`)

## Setup

```bash
git clone https://github.com/Ni8crawler18/oss-scout.git
cd oss-scout
pip install pyyaml
chmod +x contrib.sh
```

## Usage

### Discover Issues

```bash
# Scan all repos, generate ranked digest
python scout.py

# Scan a single repo
python scout.py --repo burn

# Ignore seen cache, show everything
python scout.py --refresh
```

The scout fetches open issues via `gh` CLI, scores them, and writes a markdown digest to `digest/YYYY-MM-DD.md`.

### Scoring

Issues are ranked by contributor-friendliness:

| Signal | Points |
|--------|--------|
| Has `good first issue`, `help wanted`, `bug`, `enhancement`, `documentation` label | +3 |
| Matches keywords (`rust`, `proof`, `circuit`, `inference`, `quantization`, `gpu`, etc.) | +2 per keyword |
| Low comment count (≤2) | +1 |
| No assignee | +1 |
| Updated in last 7 days | +1 |
| Older than 60 days | -5 |

### Start Contributing

```bash
# Fork, clone, and create a feature branch for an issue
./contrib.sh start tracel-ai/burn 4492

# Push branch and open a draft PR
./contrib.sh pr tracel-ai/burn

# Check active work across all cloned repos
./contrib.sh status
```

`contrib.sh start` will:
1. Fork the repo to your account (if not already forked)
2. Clone it to `repos/`
3. Add the upstream remote
4. Create a branch named `fix/<issue-number>-<description>` from upstream's default branch

### Daily Digests

Generated digests live in `digest/` as markdown files:

```
digest/
├── 2026-02-19.md
├── 2026-02-20.md
└── ...
```

Each digest groups issues by repo, ranked by score, showing labels, comment count, and assignee status.

## Configuration

Edit `config.yaml` to customize:

```yaml
repos:
  - org: your-org
    name: your-repo

labels:
  - good first issue
  - help wanted

keywords:
  - your-keyword

max_issue_age_days: 60
recent_window_days: 14
```

## Project Structure

```
oss-scout/
├── config.yaml       # Repos, labels, filters, preferences
├── scout.py          # Issue fetcher + scorer + digest generator
├── contrib.sh        # Fork/clone/branch/PR workflow helper
├── tracker.json      # Persistent state: seen issues, claimed, PRed
├── digest/           # Generated daily digests (markdown)
└── repos/            # Cloned repos live here
```

## Automating Daily Scans

Add a cron job or systemd timer:

```bash
# crontab -e
0 8 * * * cd /path/to/oss-scout && python scout.py >> /dev/null 2>&1
```

## License

MIT
