"""Offline tests for the OpenCPN/plugins catalogue pull request phases.

From weather_routing_pi's ci/tests/test_catalogue_pull_request.py, without its
fork-test phase. Identity comes from CMakeLists.txt (ci/plugin_identity.py); the build jobs are fixtures.
"""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import unittest.mock
import xml.etree.ElementTree as ET


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


prepare = module("catalogue_prepare", "prepare-alpha-artifacts.py")
embed = module("catalogue_embed", "embed-package-metadata.py")
catalogue = module("catalogue_pr", "catalogue-pull-request.py")
translations = module("catalogue_translations", "translations.py")
SCHEMA = Path(__file__).parents[1] / "catalogue" / "ocpn-plugin.xsd"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@invalid", "-c", "init.defaultBranch=master",
       "-c", "core.autocrlf=false"]
# Fixture build jobs and the platform each one builds. The tests use their own set,
# independent of .circleci/config.yml, which is the plugin's only list of build jobs.
TARGETS = {
    "build-debian-x86_64-trixie": ("debian-x86_64", "13", "x86_64"),
    "build-flatpak-aarch64-24.08": ("flatpak-aarch64", "24.08", "aarch64"),
    "build-msvc-wx32-2022": ("msvc-wx32", "10.0.20348", "x86"),
    "build-macos-universal": ("darwin-wx32", "14.3.1", "arm64;x86_64"),
}
PROFILE = prepare.profile_for("production")
PACKAGE = PROFILE["package"]


def run(*args, cwd=None):
    subprocess.run([*GIT, *args], cwd=cwd, check=True, capture_output=True)


def platform(job):
    return "-".join(TARGETS[job]).replace(";", "-")


def library_for(job):
    target = TARGETS[job][0]
    if target.startswith("msvc"):
        return PACKAGE + ".dll"
    return "lib" + PACKAGE + (".dylib" if target.startswith("darwin") else ".so")


def catalogue_xml(version, job, name=None):
    target = TARGETS[job]
    return (f"<?xml version='1.0' encoding='utf-8'?>\n<plugin version=\"1\">\n"
            f"  <name> {name or PROFILE['name']} </name>\n  <version> {version} </version>\n  <release> 0 </release>\n"
            f"  <summary>x</summary>\n  <api-version> 1.18 </api-version>\n"
            f"  <open-source> yes </open-source>\n  <author> a </author>\n"
            f"  <source>{PROFILE['source']}</source>\n"
            f"  <description> d </description>\n  <target>{target[0]}</target>\n"
            f"  <target-version>{target[1]}</target-version>\n  <target-arch>{target[2]}</target-arch>\n"
            f"  <tarball-url>https://dl.cloudsmith.io/public/{PROFILE['repository']}/raw/x.tar.gz</tarball-url>\n"
            f"  <info-url>{PROFILE['source']}</info-url>\n</plugin>\n")


class FakeGitHub:
    def __init__(self, upstream_write=False):
        self.calls, self.upstream_write = [], upstream_write

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/user":
            return {"login": "rgleason", "id": 7, "name": "Rick Gleason"}
        if path == "/repos/rgleason/plugins":
            return {"fork": True, "parent": {"full_name": "OpenCPN/plugins"}, "permissions": {"push": True}}
        if path == "/repos/OpenCPN/plugins":
            return {"permissions": {"push": self.upstream_write}}
        if "/pulls?" in path:
            return []
        if method == "POST" and path.endswith("/pulls"):
            return {"html_url": "https://github.com/example/pull/1"}
        raise AssertionError(path)


@unittest.skipUnless(shutil.which("xmllint") and shutil.which("git"), "needs xmllint and git")
class CataloguePullRequest(unittest.TestCase):
    OLD = "1.0.36.5"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.upstream = self.root / "upstream"
        (self.upstream / "metadata").mkdir(parents=True)
        (self.upstream / "tools").mkdir()
        shutil.copy(SCHEMA, self.upstream / "ocpn-plugin.xsd")
        self.url_tool(0)
        for job in TARGETS:
            # Older releases used doubled names; they must still be replaced.
            name = f"{PACKAGE}-{self.OLD}-{PACKAGE}-{self.OLD}-{platform(job)}-metadata.xml"
            (self.upstream / "metadata" / name).write_text(catalogue_xml(self.OLD, job), newline="\n")
        some_job = sorted(TARGETS)[0]
        (self.upstream / "metadata" / "other_pi-1.0.0-debian.xml").write_text(
            catalogue_xml("1.0.0", some_job, "Other"), newline="\n")
        run("init", "-q", str(self.upstream))
        run("add", ".", cwd=self.upstream)
        run("commit", "-qm", "base", cwd=self.upstream)

    def url_tool(self, code):
        tool = self.upstream / "tools" / "check-metadata-urls"
        tool.write_text(f"import sys\nprint('url check')\nsys.exit({code})\n", newline="\n")

    def publication(self, version="1.0.36.6", build="4242"):
        artifacts = self.root / f"artifacts-{version}-{build}"
        for job in TARGETS:
            directory = artifacts / job / "package"
            directory.mkdir(parents=True)
            archive = directory / f"{PACKAGE}-{version}-{job}.tar.gz"
            with tarfile.open(archive, "w:gz") as output:
                item = tarfile.TarInfo("lib/" + library_for(job))
                item.size = 7
                output.addfile(item, io.BytesIO(b"library"))
                for language in translations.languages():
                    output.addfile(tarfile.TarInfo(f"share/locale/{language}/LC_MESSAGES/opencpn-{PACKAGE}.mo"))
            root = ET.Element("plugin", version="1")
            target = TARGETS[job]
            fields = {"name": PROFILE["name"], "version": version, "release": "0",
                      "summary": "summary", "api-version": "1.18", "open-source": "yes",
                      "author": "a", "source": PROFILE["source"], "description": "d",
                      "target": target[0], "target-version": target[1], "target-arch": target[2],
                      "tarball-url": "https://invalid.example/x", "info-url": PROFILE["source"]}
            for key, value in fields.items():
                ET.SubElement(root, key).text = value
            ET.ElementTree(root).write(archive.with_name(archive.name[:-7] + ".xml"))
        output = self.root / f"publication-{version}-{build}"
        prepare.prepare(artifacts, output, "abcdef1" * 5 + "abcde", build, "production", jobs=TARGETS)
        return output

    def dry_run(self, publication, name="dry-run", **options):
        output = self.root / name
        catalogue.prepare(publication, output, "master", str(self.upstream),
                          options.get("url_wait", 0), options.get("require_live_urls", False))
        return output, json.loads((output / "report.json").read_text())

    def test_dry_run_replaces_only_same_plugin_targets_and_pushes_nothing(self):
        output, report = self.dry_run(self.publication())
        self.assertEqual(report["branch"], f"{PACKAGE}-1.0.36.6-build4242")
        self.assertEqual(len(report["added"]), len(TARGETS))
        self.assertEqual(len(report["removed"]), len(TARGETS))
        self.assertTrue(all(item["version"] == self.OLD for item in report["removed"]))
        self.assertTrue(all(line.startswith((f"A\tmetadata/{PACKAGE}-1.0.36.6-",
                                             f"D\tmetadata/{PACKAGE}-{self.OLD}-"))
                            for line in report["changes"]))
        added = [line.split("/", 1)[1] for line in report["changes"] if line.startswith("A")]
        self.assertTrue(added)
        for name in added:   # the build's XML name: <package>-<version>-<target>.xml, not doubled
            self.assertEqual(name.count(PACKAGE), 1, name)
            self.assertFalse(name.endswith("-metadata.xml"), name)
        self.assertEqual(len(list((output / "metadata").glob("*.xml"))), len(TARGETS))
        for name in ("catalogue.patch", "catalogue.diff", "pull-request.md", "SUMMARY.txt"):
            self.assertTrue((output / name).is_file(), name)
        self.assertEqual(report["phase"], "dry-run")
        self.assertEqual(report["warnings"], [])
        # Upstream itself is unchanged by a dry run.
        branches = subprocess.run(["git", "-C", str(self.upstream), "branch"], capture_output=True, text=True)
        self.assertEqual(branches.stdout.split(), ["*", "master"])

    def add_old_android_entries(self):
        """Android arm64 and armhf entries of an older release, and another plugin's."""
        names = []
        for arch in ("arm64", "armhf"):
            TARGETS[arch] = (f"android-{arch}", "16", arch)
            self.addCleanup(TARGETS.pop, arch, None)
            for name, package in ((None, PACKAGE), ("Other", "other_pi")):
                file = f"{package}-{self.OLD}-android-{arch}-16-android-{arch}.xml"
                (self.upstream / "metadata" / file).write_text(catalogue_xml(self.OLD, arch, name), newline="\n")
                names.append(file)
        run("add", ".", cwd=self.upstream)
        run("commit", "-qm", "android entries", cwd=self.upstream)
        return sorted(name for name in names if name.startswith(PACKAGE))

    def removed_android(self, report):
        return sorted(item["file"] for item in report["removed"] if item["target"][0].startswith("android"))

    def test_release_without_android_removes_the_old_android_entries(self):
        old = self.add_old_android_entries()
        TARGETS.pop("arm64"), TARGETS.pop("armhf")
        output, report = self.dry_run(self.publication())
        self.assertEqual(self.removed_android(report), old)
        self.assertEqual(len(report["removed"]), len(TARGETS) + 2)   # nothing of the other plugin
        self.assertFalse([line for line in report["changes"] if "other_pi" in line])
        self.assertIn("no longer built for Android", (output / "pull-request.md").read_text())

    def test_release_with_android_arm64_only_keeps_the_old_armhf_entry(self):
        old = self.add_old_android_entries()
        TARGETS.pop("armhf")
        output, report = self.dry_run(self.publication())
        self.assertEqual(self.removed_android(report), [name for name in old if "arm64" in name])
        self.assertEqual(report["untouched_same_plugin"], [name for name in old if "armhf" in name])
        self.assertNotIn("no longer built for Android", (output / "pull-request.md").read_text())

    def test_first_release_into_the_catalogue_only_adds(self):
        for path in (self.upstream / "metadata").glob(f"{PACKAGE}-*"):
            path.unlink()
        run("commit", "-qam", "no entries of this plugin yet", cwd=self.upstream)
        _, report = self.dry_run(self.publication())
        self.assertEqual(len(report["added"]), len(TARGETS))
        self.assertEqual(report["removed"], [])

    def test_metadata_changed_after_review_is_refused(self):
        publication = self.publication()
        xml = next(publication.glob("*.xml"))
        xml.write_bytes(xml.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "changed after review"):
            self.dry_run(publication)

    def test_downgrade_is_refused(self):
        with self.assertRaisesRegex(ValueError, "downgrade"):
            self.dry_run(self.publication("1.0.36.4"))

    def test_unreachable_urls_warn_in_dry_run_and_block_when_required(self):
        self.url_tool(1)
        run("commit", "-qam", "failing url tool", cwd=self.upstream)
        publication = self.publication()
        _, report = self.dry_run(publication)
        self.assertTrue(any("not reachable" in warning for warning in report["warnings"]))
        with self.assertRaisesRegex(ValueError, "not reachable"):
            self.dry_run(publication, "strict", require_live_urls=True)

    def test_already_catalogued_release_has_no_changes(self):
        publication = self.publication()
        self.dry_run(publication)
        run("am", "-q", str(self.root / "dry-run" / "catalogue.patch"), cwd=self.upstream)
        _, report = self.dry_run(publication, "again")
        self.assertTrue(report["no_changes"])

    def test_same_version_from_another_build_is_refused(self):
        self.dry_run(self.publication("1.0.36.6"))
        run("am", "-q", str(self.root / "dry-run" / "catalogue.patch"), cwd=self.upstream)
        rebuild = self.publication("1.0.36.6", build="4300")
        with self.assertRaisesRegex(ValueError, "already in the catalogue .* from another build; bump"):
            self.dry_run(rebuild, "rebuild")

    def fork(self):
        fork = Path(tempfile.mkdtemp(dir=self.root)) / "fork.git"
        run("clone", "-q", "--bare", str(self.upstream), str(fork))
        return fork

    def push(self, publication, reviewed, phase="upstream", fork="rgleason/plugins", github=None, **options):
        return catalogue.push(publication, reviewed, phase, fork, "token", github=github or FakeGitHub(),
                              push_url=str(options.pop("push_url", None) or self.fork()), url_wait=0, **options)

    def test_upstream_phase_opens_pr_from_fork_branch_to_opencpn(self):
        publication = self.publication()
        reviewed, report = self.dry_run(publication)
        fork, github = self.fork(), FakeGitHub()
        self.push(publication, reviewed, github=github, push_url=fork)
        method, path, body = github.calls[-1]
        self.assertEqual((method, path), ("POST", "/repos/OpenCPN/plugins/pulls"))
        self.assertEqual((body["head"], body["base"], body["draft"]),
                         ("rgleason:" + report["branch"], "master", False))
        heads = subprocess.run(["git", "-C", str(fork), "branch", "--list", report["branch"]],
                               capture_output=True, text=True).stdout.split()
        self.assertEqual(heads, [report["branch"]])
        author = subprocess.run(["git", "-C", str(fork), "log", "-1", "--format=%an <%ae>", report["branch"]],
                                capture_output=True, text=True).stdout.strip()
        self.assertEqual(author, "Rick Gleason <7+rgleason@users.noreply.github.com>")

    def test_token_never_reaches_a_command_line_or_an_error(self):
        publication = self.publication()
        reviewed, _ = self.dry_run(publication)
        secret = "github_pat_SECRET123"
        encoded = catalogue.base64.b64encode(f"x-access-token:{secret}".encode()).decode()
        seen = []
        real_run = catalogue.subprocess.run

        def spy(arguments, *args, **kwargs):
            seen.append(" ".join(map(str, arguments)))
            return real_run(arguments, *args, **kwargs)
        missing = self.root / "no-such-fork.git"   # the push fails
        output = io.StringIO()
        with unittest.mock.patch.object(catalogue.subprocess, "run", side_effect=spy), \
                redirect_stdout(output):
            with self.assertRaises(RuntimeError) as failure:
                catalogue.push(publication, reviewed, "upstream", "rgleason/plugins", secret,
                               github=FakeGitHub(), push_url=str(missing), url_wait=0)
        for text in (str(failure.exception), output.getvalue(), *seen):
            self.assertNotIn(secret, text)
            self.assertNotIn(encoded, text)

    def test_push_ignores_git_config_that_rewrites_github_to_ssh(self):
        env = catalogue.push_environment("t")
        self.assertEqual((env["GIT_CONFIG_GLOBAL"], env["GIT_CONFIG_NOSYSTEM"]), (catalogue.os.devnull, "1"))
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.https://github.com/.extraheader")
        self.assertNotIn("CATALOGUE_GITHUB_TOKEN", env)

    def test_push_requires_the_reviewed_diff(self):
        publication = self.publication()
        reviewed, _ = self.dry_run(publication)
        (self.upstream / "metadata" / "other_pi-1.0.0-debian.xml").unlink()
        old = next((self.upstream / "metadata").glob(f"{PACKAGE}-{self.OLD}-*"))
        old.unlink()
        run("commit", "-qam", "someone else changed upstream", cwd=self.upstream)
        with self.assertRaisesRegex(ValueError, "differs from the reviewed dry run"):
            self.push(publication, reviewed)

    def test_push_guards(self):
        publication = self.publication()
        reviewed, _ = self.dry_run(publication)
        with self.assertRaisesRegex(ValueError, "must not be the upstream"):
            self.push(publication, reviewed, fork="OpenCPN/plugins")
        with self.assertRaisesRegex(ValueError, "can write to OpenCPN/plugins"):
            self.push(publication, reviewed, github=FakeGitHub(upstream_write=True))
        with self.assertRaisesRegex(ValueError, "must be upstream"):
            self.push(publication, reviewed, phase="fork-test")


if __name__ == "__main__":
    unittest.main()
