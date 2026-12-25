#!/usr/bin/env bash
# Save today's star count, forks and traffic of a repository.
# GitHub keeps traffic data for 14 days only, so run this every week or two.
# The output goes to work/stats/, which git ignores: traffic data is not for publication.
# Needs: gh with push access to the repository.
#
# Usage: ./scripts/stats.sh [owner/repo]   (default: codelibs/fess)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "${SCRIPT_DIR}/lib/common.sh"

repo="${1:-codelibs/fess}"
out_dir="${SCRIPT_DIR}/../work/stats/${repo//\//_}"
today="$(date +%Y-%m-%d)"

command -v gh >/dev/null 2>&1 || {
    log_error "gh was not found"
    exit 1
}
mkdir -p "$out_dir"

counts="$(gh api "repos/$repo" --jq '[.stargazers_count, .forks_count] | @csv')"
views="$(gh api "repos/$repo/traffic/views" --jq '[.count, .uniques] | @csv')"
clones="$(gh api "repos/$repo/traffic/clones" --jq '[.count, .uniques] | @csv')"

summary="$out_dir/summary.csv"
[ -f "$summary" ] || echo "date,stars,forks,views_14d,visitors_14d,clones_14d,cloners_14d" >"$summary"
# A second run on the same day replaces that day's line.
grep -v "^$today," "$summary" >"$summary.tmp" || true
echo "$today,$counts,$views,$clones" >>"$summary.tmp"
mv "$summary.tmp" "$summary"

gh api "repos/$repo/traffic/popular/referrers" >"$out_dir/referrers-$today.json"
gh api "repos/$repo/traffic/popular/paths" >"$out_dir/paths-$today.json"

log_success "Saved to work/stats/${repo//\//_}/"
tail -n 5 "$summary"
