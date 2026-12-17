# Master release: CircleCI → Cloudsmith prod → OpenCPN/plugins

A push to master is a release candidate. It works the same way as weather_routing_pi's
release, using that plugin's scripts, adapted so they are the same in every plugin. The
plugin's identity comes from `CMakeLists.txt`, the same values the build uses
(`ci/plugin_identity.py`: package `PACKAGE`_pi, name `COMMON_NAME`, repository
`CLOUDSMITH_USER`/`CLOUDSMITH_BASE_REPOSITORY`-`PROD`, source the GitHub repository).
Run `python ci/plugin_identity.py` to see it. The build jobs are not listed anywhere else: the scripts read them from `.circleci/config.yml`
(`ci/circleci_jobs.py`; every job with a `deploy-code` step is a build job).

Alpha (other branches) and beta (tags) are unchanged: see [`PUBLISHING.md`](PUBLISHING.md).

## The flow

```
push to master → publication-contracts, publication-preflight, all build jobs
  → stage-publication → catalogue-precheck → hold-for-publication-approval (you approve)
  → publish-reviewed (Cloudsmith prod, all or nothing) → catalogue-pr-dry-run
  → catalogue-pr-auto: push branch to rgleason/plugins and open PR on OpenCPN/plugins
  → upstream checks → maintainer merges
```

| Job | Script | What it does |
|---|---|---|
| `publication-contracts` | `check-publication-config.py`, `tests/` | Checks that the release graph still has its approval and safety rules, and that the alpha, beta and test workflows build the same jobs as the release. Runs the unit tests. |
| `publication-preflight` | `check-publication-request.py` | Refuses a production release that isn't from master of this repository. |
| build jobs, step `deploy-code` | (none) | On master: keeps the tarball and XML (`retain-artifacts`), with the XML added to the tarball as `metadata.xml` so it can be imported into OpenCPN from the Artifacts tab. `stage-publication` replaces it with the final one. Uploads nothing. |
| `stage-publication` | `stage-reviewed-artifacts.sh` → `prepare-publication-artifacts.py`, `prepare-alpha-artifacts.py`, `embed-package-metadata.py`, `validate-catalogue-packages.py`, `deploy-reviewed-artifacts.py --dry-run` | Checks that every build job in `config.yml` left one package, each for a different platform, and checks each against `publication.json` (plugin name, source, version, one plugin library, no test libraries, a translation for every `po/*.po`: `translations.py`). Writes the Cloudsmith URL and version `<version>+<build>.<commit>` into each XML (Cloudsmith package names are the template's usual ones: the build's XML file name plus `-tarball` or `-metadata`), embeds it in the tarball as `metadata.xml`, validates both against the catalogue schema, and writes `reviewed-publication/publication.json` with a SHA-256 for every file. |
| `catalogue-precheck` | `catalogue-pull-request.py prepare --url-wait 0` | Builds the OpenCPN/plugins change against the catalogue as it is now and runs upstream's checks. No token, pushes nothing. The only expected warning: tarball URLs aren't live yet. |
| `hold-for-publication-approval` | | You review `reviewed-publication/publication.json` and `catalogue-precheck/SUMMARY.txt`, then approve. |
| `publish-reviewed` | `deploy-reviewed-artifacts.py` | Re-checks every SHA-256. Refuses if any build of this plugin version is already in the prod repository. Runs Cloudsmith's upload check on every file, then uploads with `--no-republish`, waiting for each to sync. If any upload fails, deletes every package this run created (`rollback.json`); otherwise writes `published.json`. |
| `catalogue-pr-dry-run` | `catalogue-pull-request.py prepare` | Clones OpenCPN/plugins, makes branch `<package>-<version>-build<N>`, removes this plugin's older XML for the same targets (whatever their file names), and all its Android XML when the release has no Android build (`tp-setup.py --android no`), and adds the new ones, named as the build named them: `<package>-<version>-<target>.xml`. Refuses a downgrade and the same version from another build. Runs upstream's checks: both schemas, `tools/check-metadata-urls` (retrying up to 5 minutes while Cloudsmith syncs) and `git diff --check`. |
| `catalogue-pr-auto` | `catalogue-pull-request.py push --phase upstream` | Rebuilds the branch and refuses unless it matches the dry run byte for byte. Refuses a token that can write to OpenCPN/plugins. Pushes the branch to the fork and opens the PR. Only this job has the `opencpn-plugins-pr` context. |

A push you don't mean to release stays on hold: leave it unapproved. Every release needs a
new version in `CMakeLists.txt`: the pipeline refuses a version already on Cloudsmith prod
or already in the catalogue from another build.

## Releasing

1. Set the new version and date in `CMakeLists.txt`, commit, push to master.
2. In CircleCI, open the `release` workflow. When it reaches the hold, check
   `stage-publication` → Artifacts → `reviewed-publication/publication.json` (repository,
   source revision, 16 inputs) and `catalogue-precheck` → `catalogue-precheck/SUMMARY.txt`.
3. Approve `hold-for-publication-approval`. The upload, dry run and PR follow. Read
   `catalogue-pr/SUMMARY.txt`; the PR link is in the `catalogue-pr-auto` log.

## When the PR job fails

`publish-reviewed` uploads to Cloudsmith prod before `catalogue-pr-auto` runs. If the PR
job fails (no `opencpn-plugins-pr` context, no token, wrong fork), the release is on
Cloudsmith but not in the catalogue. Don't re-run the whole workflow: it stops at the
upload, because that version is already on prod. Either fix the setup and use **Rerun →
Rerun from failed**, or make the PR manually, as before.

To make it manually, work in bash in your local clone of your OpenCPN/plugins fork. You
need the Cloudsmith CLI, `jq`, `wget` and `CLOUDSMITH_API_KEY`. Copy `ci/fetch-xml.sh`
into the root of the clone first. OpenCPN/plugins checks the XML files on the PR.

```
git fetch upstream                                   # upstream = OpenCPN/plugins
git checkout -b testplugin_pi-1.0.369 upstream/master
export CLOUDSMITH_API_KEY="your-api-key"
./fetch-xml.sh testplugin 1.0.369 opencpn "prod"     # saves metadata/*.xml
git rm metadata/<older testplugin file>.xml          # once for each older file
git add metadata/
git commit -m "Testplugin 1.0.369: update catalogue metadata"
git push origin testplugin_pi-1.0.369
```

Then open the PR from that branch to OpenCPN/plugins `master`. `catalogue-pr/SUMMARY.txt`
in the `catalogue-pr-dry-run` artifacts lists the older files to remove.

## One-time setup

- **Cloudsmith:** `CLOUDSMITH_API_KEY` (project environment variable), able to write to
  the prod repository (`python ci/plugin_identity.py`).
- **GitHub:** fork `rgleason/plugins` (pipeline parameter `catalogue_fork`). A classic token
  with only `public_repo`, from an account without write access to OpenCPN/plugins.
- **CircleCI context `opencpn-plugins-pr`:** variable `CATALOGUE_GITHUB_TOKEN`; project
  restriction must include this project. The expression restriction
  `pipeline.git.branch == "master"` fits.

## Using this in another plugin

Copy these files unchanged:

```
ci/catalogue-pull-request.py        ci/check-publication-config.py
ci/check-publication-request.py     ci/deploy-reviewed-artifacts.py
ci/embed-package-metadata.py        ci/prepare-alpha-artifacts.py
ci/prepare-publication-artifacts.py ci/stage-reviewed-artifacts.sh
ci/validate-catalogue-packages.py   ci/catalogue/ocpn-plugin.xsd
ci/tests/test_publication.py        ci/tests/test_catalogue_pull_request.py
ci/tests/test_catalogue_metadata.py ci/fetch-xml.sh
ci/circleci_jobs.py                 ci/plugin_identity.py
ci/translations.py
```

There is nothing to edit for the identity: it comes from `CMakeLists.txt`. The build jobs are the ones in
`.circleci/config.yml`; `publication-contracts` refuses the release if the workflows
don't all build the same jobs.

## Running the checks locally

```
python -m unittest discover -s ci/tests
python ci/check-publication-config.py
python ci/prepare-publication-artifacts.py <artifacts dir> out --channel production --build-number 1
python ci/validate-catalogue-packages.py out
python ci/deploy-reviewed-artifacts.py out --channel production --dry-run
python ci/catalogue-pull-request.py prepare out precheck --url-wait 0
```
`<artifacts dir>` holds `<build job>/package/` with each job's tarball and XML.
