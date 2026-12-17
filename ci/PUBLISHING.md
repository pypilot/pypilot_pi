# Alpha and beta publication: CircleCI → Cloudsmith

Pushes to other branches (alpha) and tag pushes (beta). A push to master is a prod
release and is described in [`RELEASE-PIPELINE.md`](RELEASE-PIPELINE.md).

The build jobs don't upload on their own. Every platform builds first; then one job
checks the whole set together, and only then is anything uploaded, all or nothing.

## The flow

```
push to any branch except master (alpha)
  all build jobs → publication-stage → publication-upload            (no approval)

tag push (beta)
  all build jobs → publication-stage
    → hold-for-release-approval (you approve) → publication-upload
```

| Job | Script | What it does |
|---|---|---|
| each build job, step `deploy-code` | `cloudsmith-upload.sh` (from `cmake/in-files/cloudsmith-upload.sh.in`) with `PUBLISH_STAGE_DIR` set | Prepares the XML and tarball as before (repository, version, tarball URL, `metadata.xml` inside the tarball), then keeps them, with a `job.json`, for the next job. Uploads nothing. |
| `publication-stage` | `ci/publish_stage.py` | Refuses the whole set if a build job of `.circleci/config.yml` left nothing, or an unknown job left something; if platforms disagree on plugin, version, repository or commit; if an XML is malformed, misses a field or fails the upstream schema (`ci/ocpn-plugins.xsd`); if a tarball URL is not the Cloudsmith URL for its repository, name, version and file; if the `metadata.xml` inside a tarball differs from the XML; if a tarball lacks a translation the plugin has in `po/` (`ci/translations.py`); or if two jobs publish the same target. Writes `staged/publication.json` with SHA-256 for every file. |
| `hold-for-release-approval` | | Tag pushes only. You check `staged/publication.json`, then approve. |
| `publication-upload` | `ci/publish_upload.py` | Re-checks every SHA-256 and the API key. Uploads every file and waits for Cloudsmith to process each one. If one fails, deletes every package this run uploaded (`rollback.json`); otherwise writes `published.json`. With `run_workflow_deploy=false` it only checks. |

## Channels

| Push | Repository | Version | Approval |
|---|---|---|---|
| any other branch, no tag | `<user>/<repo>-alpha` | `<version>+<pipeline>.<commit>` | no |
| any other branch, commit has a tag | `<user>/<repo>-beta` | the tag | no |
| tag push (workflow `tagged`) | `<user>/<repo>-beta` | the tag | yes |
| master | prod: see [`RELEASE-PIPELINE.md`](RELEASE-PIPELINE.md) | | |

A tag pipeline always goes to beta, even when the tagged commit is on master. Branches
`devel` and `tmp` are not built. Alpha and beta replace a file of the same name and
version (`--republish`); a rollback there removes the new file but cannot bring back the
replaced one.

## Setup

- `CLOUDSMITH_API_KEY` (project environment variable), able to write to the alpha and beta repositories.
- `ci/ocpn-plugins.xsd` and the `ci/ocpn-plugin.xsd` it includes are pinned copies from OpenCPN/plugins.
- CircleCI does not give secrets to builds of pull requests from forks: keep "Pass
  secrets to builds from forked pull requests" **off** in the project settings.
- The build jobs are read from `.circleci/config.yml` (`ci/circleci_jobs.py`); there is
  no separate list to keep in step.

To build and check without uploading anything, trigger a pipeline with
`run_workflow_deploy=false`.

## Building only some platforms

Trigger a pipeline (any branch) with the parameter `only` set to one or more words.
Only the build jobs whose names contain one of the words run, in the `selected`
workflow; the others stop at their first step. Nothing is staged, uploaded or released.

| `only` | Builds |
|---|---|
| (empty, the default) | Everything, in the normal workflows |
| `debian` | All Debian builds |
| `trixie` | Debian 13, both architectures |
| `flatpak-aarch64` | The aarch64 Flatpak builds |
| `msvc macos` | Windows and macOS |

## Adding or removing a platform

The build jobs are in `.circleci/config.yml`, one job per kind of build. Debian and
Flatpak run once per value of a matrix: to add Debian 15, add its codename to the
`release` lists of the Debian jobs; to add a Flatpak SDK, add it to the `sdk` lists.
Change the lists in all four workflows (`build_all`, `release`, `tagged`, `selected`).
Nothing else lists the build jobs. `python ci/check-publication-config.py` names any job
that one workflow builds and another doesn't.

## Running the checks locally

```
python3 ci/publish_stage.py <dir with one folder per build job> staged
python3 ci/publish_upload.py staged --dry-run          # no upload
```
