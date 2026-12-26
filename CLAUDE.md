# fess-workspace

## Important: Source Code Location

**ALWAYS use source code in the `repos/` directory when reading, editing, or referencing Fess-related code.** Do not search outside this directory for Fess implementation details.

## Prerequisites

- Java 21+, Maven 3.8+, Git
- yq (`brew install yq` on macOS)
- Docker (optional, for integration tests)

## Workspace Commands

```bash
# Setup
./scripts/clone.sh all              # Clone all repositories
./scripts/build.sh all              # Build all (dependency order, skip tests)
./scripts/build.sh all --with-tests # Build all with tests
./scripts/build.sh all --clean      # Clean build
./scripts/build.sh all --offline    # Offline build (mvn -o)
./scripts/build.sh all --verbose    # Stream Maven output (default: logs/build/*.log)

# Daily workflow
./scripts/sync.sh all               # Fetch and pull all repos
./scripts/sync.sh all --fetch-only  # Fetch without pulling
./scripts/sync.sh all --force       # Pull over local changes (stash and apply)
./scripts/status.sh                 # Show all repository status
./scripts/status.sh --short         # Compact output
./scripts/stats.sh                  # Save stars and traffic of codelibs/fess to work/stats/
./scripts/clean.sh                 # Clean all repos (mvn clean, npm clean, etc.)
./scripts/clean.sh --target        # Quick clean: remove build output dirs directly
./scripts/test-integration.sh      # Run integration tests (requires Docker)
./scripts/release-branch.sh        # Create/manage release branches across repos
```

Build order (`build_order` in `sets/*.yaml`): libs (corelib, curl4j, jcifs,
jhighlight, nekohtml, saml4j, spnego, fess-parent) -> fesen-httpclient -> fess-crawler ->
fess-crawler-playwright -> fess-suggest -> fess -> plugins/themes -> fess-kopf ->
docker-*/helm-charts -> fessctl -> fess-test-ui, fess-docs

## Cross-repo Build Tips

- **Building a Fess binary requires `mvn antrun:run` first, then `mvn package`.** The antrun
  plugin has no `<executions>`/`<phase>`, so the normal lifecycle never runs it. It downloads
  dbflute, modules, plugins, kopf and - via `deps.xml` -
  `src/main/webapp/WEB-INF/env/{crawler,suggest,thumbnail,chunk}/lib/jakarta.annotation-api-*.jar`.
  Those directories are **gitignored generated output**, so a *fresh git worktree* does not have
  them (`repos/fess` does, from an earlier run). Skipping the step still builds a WAR/ZIP that
  boots, but every child-process job (crawler, thumbnail, suggest, chunk) dies at DI container
  init with `NoClassDefFoundError: jakarta/annotation/PostConstruct` - the child classpath is
  only `WEB-INF/classes` + `WEB-INF/lib/*.jar` + `WEB-INF/env/<type>/lib/*.jar`, and Tomcat
  supplies that class to the webapp itself from `lib/classes`, not from `WEB-INF/lib`.
- `repos/fess` uses `<packaging>war</packaging>`. To install as jar for plugin compilation:
  1. Change `repos/fess/pom.xml` packaging to `jar`
  2. `cd repos/fess && mvn clean install -DskipTests`
  3. Revert packaging back to `war`
- **15.9 moves the S3/GCS storage clients and the four SSO authenticators out of `repos/fess`**
  into `fess-storage-{s3,gcs}` and `fess-sso-{saml,spnego,entraid,oidc}`. The storage half is
  already on `master`, so `S3StorageClient` and `GcsStorageClient` are only on `15.8.x` and earlier;
  the SSO half is fess#3430, so until that merges `repos/fess` carries the four authenticators too.
  Core keeps the extension point and the admin UI: `StorageClientFactory` resolves
  `<storage.type>StorageClient`, `SsoManager` resolves `<sso.type>Authenticator`, `FessProp` keeps
  `sso.type` and the `storage.*` accessors, and the General screen still offers all four SSO types
  (a plugin cannot supply a JSP). Each plugin reads its own `saml.*` / `spnego.*` /
  `entraid.*` / `oic.*` keys from `WEB-INF/conf/system.properties`. `sso.type=oic` is served by
  `fess-sso-oidc` - the one place a type and its repo name differ.
- **Build a `fess-sso-*` / `fess-storage-*` plugin against the same Fess minor version it is
  installed into.** An SSO plugin in an older war is not a silent mismatch: core ships its own
  `fess_sso++.xml` up to 15.8, LastaDi merges every `++` file on the class path, and the pair
  registers the same component name twice - `container.init()` still succeeds and `getComponent()`
  then throws `TooManyRegistrationComponentException`. Storage has no counterpart before 15.9:
  `fess_storage.xml` and the `<storage.type>StorageClient` lookup are both new in 15.9.
- Run `mvn formatter:format && mvn license:format` in each repo separately
- Custom repo sets: copy `sets/custom.yaml.example` to `sets/my-set.yaml`, then pass `my-set` to any script (e.g. `./scripts/build.sh my-set`)

## Gotchas

- **Default branch is `main` for every repository** (`defaults.branch` in `sets/*.yaml`); there
  are no per-repo overrides left. `master` was renamed to `main` across the workspace; each
  renamed repository keeps its pre-rename tip as `old_master`.
- `FESS_WORKSPACE_GIT_SSH=true` switches clone/sync remotes from HTTPS to SSH.
- `build.sh` writes `logs/build/<repo>.log`; without `--verbose` Maven output goes only there.
  Check that file first when a build fails.
- `repos/`, `docs/`, `work/`, `logs/`, `target/` are gitignored - local scratch, not workspace
  source. Do not `git add` them.
- `repos/` may hold checkouts no longer listed in `sets/*.yaml` (left behind when a repository is
  dropped from a set); the scripts skip them silently, so they never sync or build.

## Code Reference

Repo naming: `fess` (app), `fess-crawler*` (crawlers), `fess-suggest`, `fess-parent` (dependency
BOM), `fess-ds-*` (data stores), `fess-llm-*`, `fess-webapp-*` (plugins), `fess-sso-*` (SSO
authenticators), `fess-storage-*` (object storage clients), `fess-theme*` / `fess-themes` (themes),
`docker-*` (container images), `helm-charts` (Helm charts); the rest are CodeLibs libraries. A plugin repo's prefix is also its `PluginHelper.ArtifactType`, so
a new plugin family means a new entry there (`STORAGE` and `SSO` were added in 15.9).

See `sets/*.yaml` for full repository listings (`all.yaml`, `core.yaml`, `plugins.yaml`).

Non-repo directories:

- `docs/` - Workspace-level notes and reports
- `work/` - Scratch/working directory

## Pull Request Labels and Milestones

Applies to every repository in `sets/all.yaml`. Set both when creating a PR
(`gh pr create --label <type> --milestone <version>`), however it is opened, including through
PR-creating skills and scripts. To check and fix existing PRs, use the `fess-pr-labels` skill.

Give each PR exactly one type label, from the first rule that matches:

| # | Condition | Label |
|---|---|---|
| 1 | Nothing changes for users of a released version: docs, tests, build, refactoring, routine dependency bumps | `task` |
| 2 | Rework of code that is not in the previous release | `task` |
| 3 | The previous release does not work as promised and legitimate use can hit it (including information leaks and permission bypass) | `bug` |
| 4 | New feature, API, setting or screen | `enhancement` |
| 5 | Anything else: hardening, new limits, logging, performance, usability | `improvement` |

- A `fix:` title is not evidence; check the previous release's tag. A mixed PR that fixes a released
  defect is `bug`. Data loss is `bug` even if rare.
- `fess-docs`: the text is the product (wrong statement corrected = `bug`, text extended =
  `improvement`, new page = `enhancement`, CI = `task`). `fess-test-ui`: always `task`.
- Add `breaking` on top of the type label only for high-impact changes: a setting removed, renamed or
  given a new default; a feature removed; an incompatible public library API. API input/output/status
  changes and rejecting previously accepted use count only when the impact is clearly large (normally
  not). A required plugin update or re-index does not count.
- Milestone: the version under development **on the PR's base branch**, taken from that branch's
  `pom.xml` without `-SNAPSHOT` (repositories without one: their open milestone, for PRs to `main`
  only). Create it, title only, if it is missing. When the version is not clear, for example a
  `15.10.x` PR in a repository without `pom.xml`, leave it unset and say so. PRs that prepared an
  already released version keep their milestone as it is, set or not.
- A new repository needs these labels: `gh label clone codelibs/fess -R codelibs/<repo>`.

## Coding Standards

### Java
- Follow existing Fess coding conventions
- Use LastaFlute patterns (Actions, Forms, Services, Helpers)
- Use `@Resource` for DI, `ComponentUtil.getXyzHelper()` for helpers
- Run `mvn formatter:format && mvn license:format` before committing

### Documentation
- **Upgrade / migration instructions go in `UPGRADING.md` at the repo root, never in `README.md`.**
  Covers version-to-version steps (config key renames, removed/changed env vars, re-index or
  re-crawl requirements, migration scripts). `README.md` keeps at most a one-line link to it.
  Fess docs already call this "upgrade" (`upgrade-guide.rst`), hence `UPGRADING.md`, not `MIGRATION.md`.
- Procedures that are not tied to a version (e.g. re-crawl after swapping the embedding model) are
  operational docs and may stay in `README.md` or a topic doc.

### Scripts
- Use `set -euo pipefail`
- Source `scripts/lib/common.sh` (logging, helpers) and `scripts/lib/yaml_parser.sh` (set file parsing)
- Use `log_info`, `log_success`, `log_warn`, `log_error` for output
