#!/usr/bin/env python3
"""Save and prune the local verification harnesses under docs/harnesses, and prune work/.

report    show what takes space and what can go
save      commit scripts, configs and result files to a local git repository (no remote)
clean     delete regenerable files (dry run unless --apply)
schedule  run "clean --apply" every week with launchd (--remove to stop)
"""
import argparse
import fnmatch
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WS = Path(os.environ.get("FESS_WORKSPACE") or Path(__file__).resolve().parents[4])
ROOT = WS / "docs" / "harnesses"
GITDIR = Path(os.environ.get("FESS_HARNESS_GIT") or WS.parent / "fess-harness.git")
KEEP = ROOT / "KEEP.txt"
WORK = WS / "work"
KEEP_MARK = ".harness-keep"  # a file of this name keeps its directory under work/
KEEP_DAYS = 14

LABEL = "org.codelibs.fess-harness-clean"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = Path.home() / "Library" / "Logs" / "fess-harness-clean.log"

# Regenerable directories. Their whole content goes once nothing in them is recent or in use.
# work-* is left out on purpose: rounds keep hand-written scripts and records there.
DISPOSABLE_DIRS = ("work", "logs", "logs-*", "prev-*-logs", "node_modules", ".venv", "venv",
                   "*-venv", "__pycache__", "target")
# Scratch directories that also collect hand-written scripts and records, which save keeps.
SCRATCH_DIRS = ("work", "work-*", "logs", "logs-*", "prev-*-logs")
# Build output directories. Only the artifacts below are deleted; notes such as SUBJECT.txt stay.
DIST_DIRS = ("dist", "dist-*")
BUILD_OUTPUTS = (".zip", ".jar", ".war", ".rpm", ".deb", ".gz", ".tgz", ".tar")

CODE = {".sh", ".py", ".js", ".mjs", ".ts", ".java", ".groovy", ".sql", ".ps1", ".patch", ".diff"}
TEXT = CODE | {".yaml", ".yml", ".json", ".xml", ".md", ".txt", ".properties", ".conf", ".ini",
               ".toml", ".ldif", ".html", ".css", ".jsp", ".tpl", ".csv", ".tsv"}
SECRET_FILES = ("*.env", ".env*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
                "*.keytab", "*.cookiejar", "*cookies*.txt", "*.token", "*tokens*.json", "*.bak")
NEVER_SAVE_DIRS = ("node_modules", ".venv", "venv", "*-venv", "__pycache__", "target", "certs", "keys",
                   "WEB-INF", "fess-1[0-9].*", "opensearch-[0-9]*", ".git")
NEVER_SAVE_PATHS = ("*/live/out",)
TEXT_LIMIT = 300 * 1024
RESULT_LIMIT = 1024 * 1024  # also the hard cap that the pre-commit hook enforces

PRE_PUSH = """#!/bin/sh
echo 'fess-harness: this repository is local only' >&2
exit 1
"""
PRE_COMMIT = """#!/bin/sh
git diff --cached --no-renames --diff-filter=AM --raw --no-abbrev | awk '{print $4}' |
    git cat-file --batch-check='%%(objectsize)' |
    awk '$1 > %d {n++} END {if (n) {print "fess-harness: " n " staged files are over 1MB" > "/dev/stderr"; exit 1}}'
""" % RESULT_LIMIT


def matches(name, patterns):
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def keep_patterns():
    if not KEEP.exists():
        return []
    return [line.strip().rstrip("/") for line in KEEP.read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def kept_files():
    """(path, file holding its content) for everything KEEP.txt covers, and the lines matching nothing.

    A line names a file, a directory or a link; a link also protects what it points to."""
    patterns, used, kept = keep_patterns(), set(), []
    if not patterns:
        return kept, []
    for dirpath, dirs, files in os.walk(ROOT):
        for name in files + [d for d in dirs if os.path.islink(os.path.join(dirpath, d))]:
            path = Path(dirpath) / name
            rel = path.relative_to(ROOT).as_posix()
            hits = [p for p in patterns if matches(rel, (p, p + "/*"))]
            if not hits:
                continue
            target = path.resolve()
            if target.is_dir():
                found = [(path / f.relative_to(target), f) for f in target.rglob("*") if f.is_file()]
            else:
                found = [(path, target)] if target.is_file() else []
            if found:
                used.update(hits)
                kept.extend(found)
    return kept, [p for p in patterns if p not in used]


def human(size):
    for unit in ("B", "K", "M", "G"):
        if size < 1024 or unit == "G":
            return f"{size:.1f}{unit}" if unit == "G" else f"{size:.0f}{unit}"
        size /= 1024


# ---------- save ----------

def saveable_files(too_large):
    for dirpath, dirs, files in os.walk(ROOT):
        rel = Path(dirpath).relative_to(ROOT)
        dirs[:] = [d for d in dirs
                   if not matches(d, NEVER_SAVE_DIRS)
                   and not os.path.islink(os.path.join(dirpath, d))
                   and not os.path.exists(os.path.join(dirpath, d, ".git"))
                   and not matches((rel / d).as_posix(), NEVER_SAVE_PATHS)]
        in_dist = any(matches(p, DIST_DIRS) for p in rel.parts)
        in_results = any(p.startswith("results") for p in rel.parts)
        in_corpus = any(p.startswith("corpus") for p in rel.parts)
        in_scratch = any(matches(p, SCRATCH_DIRS) for p in rel.parts)
        for name in files:
            path = Path(dirpath) / name
            if path.is_symlink() or matches(name, SECRET_FILES):
                continue
            ext = path.suffix.lower()
            large = ext in CODE | {".tsv", ".html", ".md"}
            limit = RESULT_LIMIT if large else TEXT_LIMIT
            if in_dist:
                wanted = ext in CODE or matches(name, ("SUBJECT*", "*.sha256"))
            elif in_results:
                wanted = ext in CODE | {".tsv", ".md", ".yaml", ".yml"}
            elif in_scratch:
                wanted = ext in CODE | {".tsv", ".md"}
            elif in_corpus:
                wanted = ext in CODE
            else:
                wanted = ext in TEXT or name.startswith(("Dockerfile", "Makefile"))
            if not wanted:
                continue
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                continue
            if size <= limit:
                yield (rel / name).as_posix()
            else:
                too_large.append((ext not in CODE | {".md"}, (rel / name).as_posix()))


def git(*args, **kwargs):
    cmd = ["git", f"--git-dir={GITDIR}", f"--work-tree={ROOT}", "--literal-pathspecs", *args]
    return subprocess.run(cmd, check=kwargs.pop("check", True), cwd=ROOT, **kwargs)


def ensure_repo():
    if not GITDIR.exists():
        print(f"creating a new repository at {GITDIR}")
        subprocess.run(["git", "init", "-q", "--bare", str(GITDIR)], check=True)
    git("config", "core.bare", "false")
    (GITDIR / "hooks").mkdir(exist_ok=True)
    for name, body in (("pre-push", PRE_PUSH), ("pre-commit", PRE_COMMIT)):
        hook = GITDIR / "hooks" / name
        hook.write_text(body)
        hook.chmod(0o700)
    git("config", "core.hooksPath", str(GITDIR / "hooks"))
    git("config", "commit.gpgsign", "false")  # a passphrase prompt would stop the unattended run
    if git("remote", capture_output=True, text=True).stdout.strip():
        sys.exit(f"{GITDIR} has a remote configured. This repository must stay local.")


def scan_staged():
    """Name the newly staged files that look like they hold a secret. Values are never shown."""
    if not shutil.which("gitleaks"):
        print("WARN: gitleaks is not installed; staged files were not scanned")
        return
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        env = {**os.environ, "GIT_DIR": str(GITDIR), "GIT_WORK_TREE": str(ROOT)}
        subprocess.run(["gitleaks", "git", "--staged", "--redact", "--no-banner", "--log-level", "error",
                        "--report-format", "json", "--report-path", str(report), "."],
                       cwd=ROOT, env=env, check=False, stdout=subprocess.DEVNULL)
        if not report.exists():
            print("WARN: gitleaks produced no report; staged files were not scanned")
            return
        findings = json.loads(report.read_text() or "[]")
    files = sorted({f["File"] for f in findings})
    if files:
        print(f"gitleaks flagged {len(findings)} values in {len(files)} newly staged files (local only):")
        for name in files[:20]:
            print(f"  {name}")
        if len(files) > 20:
            print(f"  ... and {len(files) - 20} more")


def save(message):
    ensure_repo()
    too_large = []
    files = sorted(saveable_files(too_large))
    if too_large:
        print(f"not saved, over the size limit: {len(too_large)} files (scripts and notes first)")
        for _, name in sorted(too_large)[:15]:
            print(f"  {name}")
    files = [f for f in files if os.path.isfile(ROOT / f)]  # harnesses may be running
    # No "add -u": a file that later disappears from disk stays in the repository.
    git("add", "-f", "--pathspec-from-file=-", "--pathspec-file-nul", input="\0".join(files).encode())
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print(f"nothing new to save ({len(files)} files tracked)")
        return
    scan_staged()
    git("commit", "-q", "-m", message)
    print(f"saved: {len(files)} files -> {GITDIR}")


# ---------- clean ----------

def tree_stat(path):
    """Size, last change and whether a git checkout sits inside. ctime catches freshly unpacked files."""
    size, newest, has_git = 0, 0.0, False
    stack = [str(path)]
    while stack:
        current = stack.pop()
        try:
            st = os.lstat(current)
            if os.path.isdir(current) and not os.path.islink(current):
                with os.scandir(current) as entries:
                    for entry in entries:
                        has_git = has_git or entry.name == ".git"
                        stack.append(entry.path)
        except FileNotFoundError:
            newest = time.time()  # something is changing this tree right now
            continue
        size += st.st_blocks * 512
        newest = max(newest, st.st_mtime, st.st_ctime)
    return size, newest, has_git


def query(*cmd):
    """Output of a command that protects files from deletion, so a failure must stop the run."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=120, check=False)
    except subprocess.TimeoutExpired:
        sys.exit(f"{cmd[0]} did not answer; nothing was deleted")
    # lsof exits non-zero on harmless warnings, so only an empty answer counts against it.
    if done.returncode and (cmd[0] != "lsof" or not done.stdout):
        sys.exit(f"{cmd[0]} failed; nothing was deleted. {done.stderr.strip()[:200]}")
    return done.stdout


def paths_in_use():
    """Paths under the workspace that a process has open, and those a container has mounted."""
    out = query("lsof", "-n", "-Fn")
    opened = {line[1:] for line in out.splitlines() if line.startswith("n" + str(WS))}
    mounted = set()
    if shutil.which("docker"):
        ids = query("docker", "ps", "-aq").split()
        if ids:
            mounts = query("docker", "inspect", "-f", "{{range .Mounts}}{{println .Source}}{{end}}", *ids)
            mounted = {line for line in mounts.splitlines() if line.startswith(str(WS))}
    return opened, mounted


def busy(path, opened, mounted):
    """Something inside the path is open or mounted, or a parent of the path is mounted."""
    name = str(path)
    return (any(u == name or u.startswith(name + "/") for u in opened | mounted)
            or any(name.startswith(m + "/") for m in mounted))


def candidates(only):
    top = ROOT / only if only else ROOT
    if only and (only in (".", "..") or Path(only).name != only or top.is_symlink()) or not top.is_dir():
        sys.exit(f"no such harness: {top}")
    for dirpath, dirs, files in os.walk(top):
        here = Path(dirpath)
        if ".git" in dirs or ".git" in files:
            dirs.clear()
            continue
        # results*/ is evidence, including the logs and scripts inside it.
        dirs[:] = [d for d in dirs if not d.startswith("results")]
        for name in list(dirs):
            if matches(name, DISPOSABLE_DIRS):
                dirs.remove(name)
                if not (here / name).is_symlink():
                    yield here / name
        if any(matches(p, DIST_DIRS) for p in here.relative_to(ROOT).parts):
            for name in files:
                if name.lower().endswith(BUILD_OUTPUTS) and not (here / name).is_symlink():
                    yield here / name


def work_disposable(path):
    """A directory under work/ whose content a build, an install or a download brings back."""
    name = path.name
    if name in ("node_modules", "__pycache__"):
        return True
    if name == "target":
        return (path.parent / "pom.xml").is_file()
    if matches(name, (".venv", "venv", "*-venv")):
        return (path / "pyvenv.cfg").is_file()
    # Distributions are told by their content: copies are often renamed.
    if (path / "bin" / "fess").is_file() and (path / "app" / "WEB-INF").is_dir():
        return True
    if (path / "bin" / "opensearch").is_file() and (path / "lib").is_dir():
        return True
    return (path / "org" / "apache" / "maven" / "plugins").is_dir()  # a Maven repository


def work_output(name):
    """A single file that a build produces. Other archives may hold results."""
    name = name.lower()
    return name.endswith((".jar", ".war", ".rpm", ".deb")) or (
        name.startswith(("fess-", "opensearch-")) and name.endswith((".zip", ".tar", ".tar.gz", ".tgz")))


def work_candidates():
    """Unlike docs/harnesses, logs, data and nested work directories stay."""
    for dirpath, dirs, files in os.walk(WORK):
        here = Path(dirpath)
        if ".git" in dirs or ".git" in files or KEEP_MARK in files:
            dirs.clear()
            continue
        for name in list(dirs):
            path = here / name
            if not path.is_symlink() and work_disposable(path):
                dirs.remove(name)
                yield path
        for name in files:
            if work_output(name) and not (here / name).is_symlink():
                yield here / name


def label(path):
    parts = path.relative_to(WS).parts
    return f"work/{parts[1]}" if parts[0] == "work" else parts[2]


def classify(limit, only, kept):
    protected = set()
    for path, target in kept:
        for p in (path, target):
            protected.update((p, *p.parents))
    opened, mounted = paths_in_use()
    found = list(candidates(only))
    if not only and WORK.is_dir() and not WORK.is_symlink():
        found += work_candidates()
    entries = {}
    for path in found:
        size, newest, has_git = tree_stat(path)
        # A single file under work/ goes only when its whole top-level entry has been left alone.
        if WORK in path.parents and not path.is_dir():
            top = WORK / path.relative_to(WORK).parts[0]
            if top not in entries:
                entries[top] = tree_stat(top)[1]
            newest = max(newest, entries[top])
        marked = path.is_dir() and any(path.rglob(KEEP_MARK))
        if path in protected or marked:
            state = "kept"
        elif has_git:
            state = "git checkout"
        elif busy(path, opened, mounted):
            state = "in use"
        elif newest > limit:
            state = "recent"
        else:
            state = "delete"
        yield state, size, path


def summarize(rows):
    totals, per_harness = {}, {}
    for state, size, path in rows:
        totals[state] = totals.get(state, 0) + size
        if state == "delete":
            name = label(path)
            per_harness[name] = per_harness.get(name, 0) + size
    print("regenerable files by state: " + ", ".join(f"{k} {human(v)}" for k, v in sorted(totals.items())))
    for name, size in sorted(per_harness.items(), key=lambda kv: -kv[1])[:15]:
        print(f"  delete {human(size):>7}  {name}")


def keep_problems(unmatched):
    problems = [] if keep_patterns() else [f"{KEEP} is missing or empty"]
    return problems + [f"KEEP.txt line matches nothing: {line}" for line in unmatched]


def clean(days, only, apply):
    # Taken before anything else, so that what is written while this runs counts as recent.
    limit = time.time() - days * 86400
    kept, unmatched = kept_files()
    problems = keep_problems(unmatched)
    for problem in problems:
        print(f"WARN: {problem}")
    if apply and problems:
        sys.exit("nothing was deleted: fix KEEP.txt first")
    if apply:
        save("before clean")
    rows = list(classify(limit, only, kept))
    summarize(rows)
    doomed = sorted((r for r in rows if r[0] == "delete"), key=lambda r: -r[1])
    print(f"{len(doomed)} paths to delete; largest:")
    for _, size, path in doomed[:25]:
        print(f"  {human(size):>7}  {path.relative_to(WS)}")
    if not apply:
        print("dry run: nothing was deleted (add --apply to delete)")
        return None
    opened, mounted = paths_in_use()
    count = total = 0
    for _, size, path in doomed:
        if busy(path, opened, mounted) or tree_stat(path)[1] > limit:
            print(f"skipped, changed or came into use: {path.relative_to(WS)}")
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as e:
            print(f"could not delete {path.relative_to(WS)}: {e.strerror}")
            continue
        count, total = count + 1, total + size
    print(f"deleted {count} paths, {human(total)}")
    return human(total)


def notify(text):
    subprocess.run(["osascript", "-e", f'display notification "{text}" with title "fess-harness"'],
                   capture_output=True, check=False)


def schedule(remove):
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True, check=False)
    if remove:
        PLIST.unlink(missing_ok=True)
        print("removed the weekly cleanup")
        return
    # launchd starts with a bare environment: without docker on PATH, mounted directories go unnoticed.
    found = [shutil.which(tool) for tool in ("git", "docker", "gitleaks")]
    dirs = [str(Path(f).parent) for f in found if f] + ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    job = {
        "Label": LABEL,
        # The system Python stays when a version manager removes the one in use now.
        "ProgramArguments": ["/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable, "-I", str(Path(__file__).resolve()), "clean", "--apply", "--notify"],
        "EnvironmentVariables": {"PATH": os.pathsep.join(dict.fromkeys(dirs)), "LANG": "en_US.UTF-8"},
        "StartCalendarInterval": {"Weekday": 1, "Hour": 12, "Minute": 0},
        "StandardOutPath": str(LOG),
        "StandardErrorPath": str(LOG),
    }
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps(job))
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print(f"Mondays at 12:00 (or at the next wake); log: {LOG}")


def report(days):
    free = shutil.disk_usage(ROOT).free
    print(f"free disk: {human(free)}")
    sizes = {p.name: tree_stat(p)[0] for p in ROOT.iterdir() if p.is_dir()}
    print(f"docs/harnesses: {human(sum(sizes.values()))}")
    for name, size in sorted(sizes.items(), key=lambda kv: -kv[1])[:8]:
        print(f"  {human(size):>7}  {name}")
    kept, unmatched = kept_files()
    for problem in keep_problems(unmatched):
        print(f"WARN: {problem}")
    summarize(classify(time.time() - days * 86400, None, kept))
    work = WS / "work"
    if work.is_dir():
        entries = sorted(((*tree_stat(p), p) for p in work.iterdir() if p.is_dir()), key=lambda e: -e[0])
        print(f"work/: {human(sum(e[0] for e in entries))} (only the regenerable files counted above are deleted)")
        for size, newest, has_git, path in entries[:15]:
            age = int((time.time() - newest) // 86400)
            note = "  git checkout inside" if has_git else ""
            print(f"  {human(size):>7}  changed {age}d ago  {path.name}{note}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("report").add_argument("--days", type=int, default=KEEP_DAYS)
    sub.add_parser("save").add_argument("-m", "--message", default=time.strftime("save %Y-%m-%d %H:%M"))
    cleaner = sub.add_parser("clean")
    cleaner.add_argument("--days", type=int, default=KEEP_DAYS, help="protect anything changed within this many days")
    cleaner.add_argument("--only", help="limit to one directory under docs/harnesses")
    cleaner.add_argument("--apply", action="store_true", help="actually delete")
    cleaner.add_argument("--notify", action="store_true", help="show the outcome as a macOS notification")
    sub.add_parser("schedule").add_argument("--remove", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    if not ROOT.is_dir():
        sys.exit(f"no harness directory: {ROOT}")
    if args.command == "report":
        report(args.days)
    elif args.command == "save":
        save(args.message)
    elif args.command == "schedule":
        schedule(args.remove)
    else:
        print(time.strftime("== clean %Y-%m-%d %H:%M"), flush=True)
        try:
            freed = clean(args.days, args.only, args.apply)
        except BaseException:
            if args.notify:
                notify("cleanup failed, see the log")
            raise
        if args.notify:
            notify(f"cleanup deleted {freed}")


if __name__ == "__main__":
    main()
