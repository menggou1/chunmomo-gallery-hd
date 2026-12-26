#!/usr/bin/env bash
set -euo pipefail

if [[ ! "$RESUME_RUN" =~ ^[1-9][0-9]*$ || ! "$RESUME_ATTEMPT" =~ ^[1-9][0-9]*$ ]]; then
    echo "Resume run and attempt must be positive integers." >&2
    exit 1
fi
workflow=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$RESUME_RUN" \
    --jq '[.path, .head_branch, .event] | join(" ")')
if [[ "$workflow" != ".github/workflows/repair-metadata.yml main workflow_dispatch" ]]; then
    echo "Checkpoint must come from repair-metadata.yml on main." >&2
    exit 1
fi
gh run download "$RESUME_RUN" --name "metadata-checkpoint-$RESUME_ATTEMPT" \
    --dir work/metadata/checkpoint
