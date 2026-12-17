# Adding the CI release automation and catalogue PR to another plugin

These steps copy testplugin_pi's release pipeline into another plugin. After them, a push to master builds every platform, waits for your approval, uploads to Cloudsmith prod and opens a PR on OpenCPN/plugins. Full details: `ci/RELEASE-PIPELINE.md` and `ci/PUBLISHING.md` in testplugin_pi.

## The setup script

`tp-setup.py` in testplugin_pi does steps 1 and 3 for one plugin or many, and prints step 4 with the plugin's names filled in. It commits and pushes nothing.

```
python tp-setup.py "../*_pi"                  # check: ready, copy (needs --copy), skip or FAIL
python tp-setup.py --copy ../watchdog_pi       # run tp-copy, then check
python tp-setup.py --copy --remove-obsolete ../watchdog_pi   # also git rm the files the template dropped
python tp-setup.py --copy --armhf yes ../pypilot_pi         # also build for 32-bit Raspberry Pi and older systems
```

`--armhf yes` adds build jobs the template dropped to the plugin's `.circleci/config.yml`, in every workflow: Debian armhf (bookworm, trixie), Ubuntu 22.04 (jammy) and Flatpak 22.08. `--armhf no` leaves them out. Without `--armhf`, a plugin that already has them keeps them, and a plugin whose old `config.yml` builds armhf gets a warning to choose. Debian 11 is not included: packages its builds need are no longer on the Debian servers, and one failed build blocks the whole release.

Android is built for arm64 only (the armhf build is no longer added; a catalogue entry from an older armhf release stays until it is removed by hand). `--android no` leaves the Android build out of the plugin's `.circleci/config.yml`, for a plugin that doesn't work on Android; the catalogue PR of its next release then also removes its old Android entries, arm64 and armhf. `--android yes` puts the build back. It works with or without `--armhf yes`. Without `--android`, a plugin already on this pipeline keeps what it has; any other gets the Android builds.

`--copy` runs tp-copy (option A below) and needs a plugin with no uncommitted changes, next to testplugin_pi. The script skips plugins that are not for this pipeline (Shipdriver template, weather_routing_pi, xweather_routing_pi, dashboard_tactics_pi, and ocpn_draw_pi and xgrib_pi, which are not ours) and refuses one whose identity can't be read from `CMakeLists.txt`. Comparing `CMakeLists.txt` with testplugin_pi's stays a manual step.

The script also compares the plugin's `opencpn-libs` submodule commit with testplugin_pi's. An older one gets a warning: it lacks fixes the template's builds need (`#include <cstdint>` in the API headers for newer GCC, and `SENTENCE::operator+=(unsigned long long)` for 32-bit MSVC when the plugin links NMEA0183). tp-copy does not touch the submodule: run `mod-update` in the plugin and commit. A newer commit is fine. The comparison uses testplugin_pi's own `opencpn-libs` clone and fetches nothing.

The script checks `LONG_DESCRIPTION` (and `XML_DESCRIPTION`, if the plugin sets it) in `CMakeLists.txt` for trailing whitespace. The description is a line of its own in every catalogue XML, and OpenCPN/plugins rejects trailing whitespace, so `catalogue-precheck` would fail the release (weatherfax_pi 1.10.19.0 did, on `"...sites. "`). Without `--copy` this is a FAIL; `--copy` strips it before copying, the only change the script makes to the plugin's own `CMakeLists.txt`. Spaces inside other values, such as `PACKAGE_CONTACT "Sean D'Epagnier "`, end up mid-line (`<author> ... </author>`) and are fine.

Before copying, the script checks the `.sh` files tp-copy copies from testplugin_pi (root, `.circleci/`, `ci/`, `cmake/`, `msvc/`, `build-deps/`, `buildosx/`, `mingw/`). If any has Windows (CRLF) line endings, which bash can't run, `--copy` refuses and names them; without `--copy` it only warns.

tp-copy only copies; it removes nothing but an old `ci/publication.json`. The script lists what is left over: the root files the template dropped (`.travis.yml`, `appveyor.yml`, `bld.bat`, `compile.bat`, `make-new-plugin.sh`, `submod-up.bat`, `update_submodule_branch.sh` (now `mod-update.sh`); `--remove-obsolete` removes exactly these with `git rm`), files in the template's folders that the template doesn't have (often the plugin's own, such as `cmake/FindPortaudio.cmake`; never removed), and CI files the plugin's committed `config.yml` runs that the template's doesn't (its own jobs would be lost when tp-copy replaces `config.yml`).

## 1. Copy the files from testplugin_pi

**Option A, the whole TP template (recommended):** with testplugin_pi next to the plugin (`../testplugin_pi`), copy `tp-copy.bat` (Windows) or `tp-copy.sh` into the plugin's folder and run it there. It copies `.circleci/`, `ci/` (with `ci/tests/` and `ci/catalogue/`), `cmake/`, `msvc/`, `build-deps/`, `buildosx/`, `mingw/` and the root template files, and removes an old `ci/publication.json`. This also brings the build scripts and CMake template files the build jobs need (for example `ci/circleci-build-msvc-64.bat` and the Debian forky support), so use it unless the plugin's template is already current. Then compare `CMakeLists.txt` with testplugin_pi's, as the script reminds you.

**Option B, the release pipeline only** (the plugin already has the current TP template). Copy these unchanged:

```
ci/catalogue-pull-request.py        ci/check-publication-config.py
ci/check-publication-request.py     ci/deploy-reviewed-artifacts.py
ci/embed-package-metadata.py        ci/prepare-alpha-artifacts.py
ci/prepare-publication-artifacts.py ci/stage-reviewed-artifacts.sh
ci/validate-catalogue-packages.py   ci/publish_stage.py
ci/publish_upload.py                ci/fetch-xml.sh
ci/circleci_jobs.py                 ci/plugin_identity.py
ci/translations.py
ci/ocpn-plugins.xsd                 ci/ocpn-plugin.xsd
ci/catalogue/ocpn-plugin.xsd        ci/tests/
ci/RELEASE-PIPELINE.md              ci/PUBLISHING.md
ci/ADDING-TO-A-PLUGIN.md            cmake/in-files/cloudsmith-upload.sh.in
.circleci/config.yml
```

If the plugin's `cmake/`, `msvc/` or `ci/circleci-build-*` files come from an older template, use option A instead.

## 2. Edit the plugin's own settings

| File | What to change |
| --- | --- |
| `.circleci/config.yml` | Keep only the build jobs this plugin builds, in all four workflows (`build_all`, `release`, `tagged`, `selected`). Debian and Flatpak are matrices: change the `release` list (e.g. `[bookworm, trixie, forky]`) or the `sdk` list (e.g. `["24.08", "25.08", "26.08"]`). Set the `catalogue_fork` default to `<your-github-user>/plugins`. Leave the `only` default empty. |
| `CMakeLists.txt` | `PACKAGE`, `COMMON_NAME`, `CLOUDSMITH_USER`, `CLOUDSMITH_BASE_REPOSITORY` (the repository name without `-prod`) and `PROD`. The release scripts read the plugin's identity from these (`ci/plugin_identity.py`); there is no separate identity file. Check it with `python ci/plugin_identity.py`. |

## 3. Check locally

The config check reads `config.yml`, so it needs PyYAML (`python -m pip install PyYAML`).

```
python -m unittest discover -s ci/tests
python ci/check-publication-config.py
```

Both must pass. The second one checks that every workflow in `config.yml` builds the same jobs, and names any job that one workflow builds and another doesn't.

## 4. Set up CircleCI

1. Make sure the plugin's alpha, beta and prod repositories exist on Cloudsmith.
2. Add `CLOUDSMITH_API_KEY` as a project environment variable.
3. In **Project Settings → Advanced**, leave **Pass secrets to builds from forked pull requests** off.
4. In **Organization Settings → Contexts → `opencpn-plugins-pr`**, add this project to the project restriction. Plugins in the same CircleCI organization share this context and its `CATALOGUE_GITHUB_TOKEN`, so you set them up only once. A plugin in another organization needs its own context and token.

## 5. Test, then release

1. Trigger a pipeline on a branch with the parameter `only` set, e.g. `trixie msvc`. Only the matching builds run, nothing is uploaded, and each job's tarball and XML are on its **Artifacts** tab.
2. Push to a branch other than master. All builds run and the alpha build is uploaded to `<plugin>-alpha`.
3. Raise the version in `CMakeLists.txt`, commit and push to master.
4. In CircleCI, check the artifacts at `hold-for-publication-approval`, then approve. The upload and the OpenCPN/plugins PR follow.

If the PR job fails, the release is already on Cloudsmith prod. Use **Rerun → Rerun from failed** after fixing the setup, or make the PR manually with `ci/fetch-xml.sh` (see `ci/RELEASE-PIPELINE.md`).
