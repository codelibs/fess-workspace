---
name: fess-pr-labels
description: Checks the type label, breaking label and milestone of pull requests in the Fess repositories and fixes wrong or missing ones. Use when asked to check, review or fix PR labels or milestones.
---

# Fess PR Label Check

The rules are in the workspace `CLAUDE.md`, "Pull Request Labels and Milestones". Apply them as written.

## 1. Scope

Use what the user names (PRs, a repository, a milestone, a period). Otherwise take every open PR and
every PR merged since the last Fess release, in the repositories of `sets/all.yaml`. From that default,
leave out PRs that belong to an already released version: those with its milestone, and those that
prepared that release.

## 2. Collect

Search the organisation instead of querying repository by repository:

```bash
gh release view -R codelibs/fess --json tagName,publishedAt
gh api -X GET search/issues --paginate -f per_page=100 -f q='org:codelibs is:pr is:open' --jq '.items[] | [(.repository_url|split("/")|last), .number, (.pull_request.merged_at // .state), (.milestone.title // "-"), ([.labels[].name]|join(",")), .title] | @tsv'
```

Run the second command again with `q='org:codelibs is:pr is:merged merged:>=<publishedAt date>'`.

- Drop repositories that are not in `sets/all.yaml`, and PRs closed without merging (`closed` in the
  third column).
- For a named milestone use `milestone:<title>`. Libraries and `helm-charts` number their versions
  independently, so a Fess version does not match them.
- A search returns at most 1000 results, and the merged PRs of one release cycle can exceed that.
  Check the size first (the same query with `-f per_page=1 --jq .total_count` and no `--paginate`), then
  split the period with `merged:<from>..<to>`.

## 3. Judge

- Find the mechanical problems first: no type label, more than one, or no milestone.
- Then check that the type of every other PR in scope is right, from its title, body and diff. When the
  answer depends on whether the code was released, look at the previous release's tag
  (`git -C repos/<repo> fetch --tags`, then `git -C repos/<repo> show <tag>:<path>`).
- Above about 50 PRs, split them by repository among subagents and give each the rules.

## 4. Fix

- A request to check labels includes fixing them. Change nothing only when the user says to report only.
- First save the current labels and milestone of every PR you will change to a new
  `docs/pr-label-changes-<YYYY-MM-DD-HHMM>.tsv`, so the change can be reverted.
- Add `breaking` only when the rule is clearly met and list borderline cases for the user. Do not remove
  `breaking` without asking.
- Leave other labels, such as `dependencies`, alone.

```bash
gh api -X POST repos/codelibs/<repo>/issues/<number>/labels -f 'labels[]=<label>'
gh api -X DELETE repos/codelibs/<repo>/issues/<number>/labels/<label>
gh api --paginate 'repos/codelibs/<repo>/milestones?state=all' --jq '.[] | [.number, .title] | @tsv'
gh api -X POST repos/codelibs/<repo>/milestones -f title=<version>
gh api -X PATCH repos/codelibs/<repo>/issues/<number> -F milestone=<milestone number>
```

Write literal values into these commands and put loops in a script file. With many changes, pause
between writes to stay under GitHub's secondary rate limit.

## 5. Verify and report

Run the collect step again and confirm that each PR in scope has exactly one type label and a milestone,
except where the rule leaves the milestone unset. Report a table of PR, before and after, and reason,
followed by the PRs without a milestone and the borderline `breaking` cases.
