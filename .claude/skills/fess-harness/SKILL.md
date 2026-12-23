---
name: fess-harness
description: Saves and prunes the local verification harnesses under docs/harnesses and prunes work/. Use at the end of a test round, when disk space runs low, or when restoring harness code and results.
---

# Harness Retention

Harness code and results live in `docs/harnesses/` (gitignored). To write or run a harness, use
`fess-verify-harness`; this skill covers what happens to it afterwards.

Run the tool from the workspace root. It needs Python 3.9+, `git` and `lsof` on macOS or Linux, and
uses `docker` and `gitleaks` when they are on `PATH`.

```bash
python3 -I .claude/skills/fess-harness/scripts/harness.py <report|save|clean>
```

## What is kept

| Class | Examples | Where it goes |
|---|---|---|
| Source | scripts, compose files, configs, briefs, reports (also the scripts left in `work*` and `logs*`) | `save`: local git `../fess-harness.git`, no remote |
| Evidence | `.tsv` and `.md` under `results*/` | `save` |
| Builds to keep | frozen subject builds (SNAPSHOT ZIPs, plugin jars) that a report cites or a later round compares against | a pattern in `docs/harnesses/KEEP.txt`; stays on disk, never committed |
| Regenerable | `work`, `logs*`, `prev-*-logs`, `node_modules`, venvs, `__pycache__`, `target`, and builds in `dist*` not listed in `KEEP.txt` | `clean` deletes them once unchanged for 14 days |
| Everything else | not classified | never deleted by the tool |

Public release ZIPs can be downloaded again and need no `KEEP.txt` entry. Secret files (`*.env`,
keys, keytabs, cookie jars) are never saved: setup scripts must be able to recreate them.

`KEEP.txt` has one `fnmatch` pattern per line, relative to `docs/harnesses`; `*` also matches `/`.
A line can name a file, a directory or a link (which also protects its target). `clean --apply`
refuses to run while `KEEP.txt` is missing or has a line that matches nothing. Anything a later round
needs must be listed there or live outside the regenerable directories. `work-*` is never cleaned, nor
is a `results*/` that is not inside a regenerable directory.

`save` takes text files only: scripts, `.md`, `.tsv` and `.html` up to 1MB, other files up to 300KB.
It lists what it left out for size, and the repository's pre-commit hook rejects anything over 1MB.
From `work*` and `logs*` it takes only scripts, `.tsv` and `.md`, so configs left there are lost when
`clean` removes them. It only adds and updates: a file that later disappears from disk stays in the
repository. To get one back:

```bash
git --git-dir=../fess-harness.git log --oneline -- <path under docs/harnesses>
git --git-dir=../fess-harness.git --work-tree=docs/harnesses checkout <commit> -- <path>
```

## At the end of a round

1. `report` - disk use, what is deletable, the largest directories under `work/`.
2. Update `KEEP.txt`: add the builds the next round compares against, drop what is no longer needed.
3. `save -m "<round name>"`. It names staged files in which `gitleaks` found secret-like values.
4. `clean` - a dry run. Show the user the list, and run `clean --apply` by hand only after they agree.
   `--only <harness>` limits it to one directory; `--days N` changes the protected age.

`clean` skips git checkouts and anything open in a process, mounted in a container, listed in
`KEEP.txt` or changed within `--days` (default 14). A stack that is stopped but will be resumed looks unused, so
check running sessions and `docker ps -a` before `--apply`.

## Rules

- Never add a remote to `../fess-harness.git`, and never upload or share it. It can hold throwaway
  credentials and other internal information.
- Never commit anything from `docs/harnesses` to this workspace repository, which is public.
- Do not copy harness output, host names, account names or home paths into this skill.

## `work/`

`clean` also deletes from `work/`, once unchanged for 14 days: Maven repositories, unpacked Fess and
OpenSearch distributions (with their data, logs and edited configs), `node_modules`, Maven `target`
and Python venvs. A single JAR, WAR, RPM, DEB or `fess-*`/`opensearch-*` archive goes only when
nothing in its top-level `work/` entry has changed for 14 days. Other scripts, notes, results,
archives, logs and data stay, and so does everything inside a git checkout. To keep a directory, put
a file named `.harness-keep` in it. Nothing under `work/` is saved: what is deleted there cannot be
restored.

`report` lists the largest directories. Review the rest by hand and delete only after the user
agrees; remove a checkout that `git -C repos/<repo> worktree list` shows with `git worktree remove`.

## Running it on a schedule

`clean --apply` can run unattended. Set the job up on the machine itself, with its own scheduler, and
keep it out of this repository. A weekly crontab line, for example:

```
0 12 * * 1  cd /path/to/fess-workspace && PATH="$PATH:/usr/local/bin" python3 -I .claude/skills/fess-harness/scripts/harness.py clean --apply >> /path/to/clean.log 2>&1
```

- Make sure the job's `PATH` reaches `git`, `lsof` and `docker`. Without `docker`, directories mounted
  in containers are not noticed; the log then says so.
- Each run saves `docs/harnesses` first. It deletes nothing while `KEEP.txt` has a problem or when
  `lsof` or `docker` cannot answer (Docker stopped, for example).
- Nobody checks idle stacks for it: give anything that will rest for more than two weeks a
  `.harness-keep` file or a `KEEP.txt` line. Under `logs*`, `.txt` files are not saved.
