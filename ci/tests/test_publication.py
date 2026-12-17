"""Release regression tests for identities, destinations and the Cloudsmith upload.

From weather_routing_pi's ci/tests/test_publication.py. The package and repository
come from CMakeLists.txt (ci/plugin_identity.py), the build jobs from fixtures; the weather_routing_pi-only tests
(Windows wx ABI, xweather-alpha, recovery of earlier workflows) are not included.
"""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


prepare = module("release_prepare", "prepare-alpha-artifacts.py")
embed = module("release_embed", "embed-package-metadata.py")
deploy = module("release_upload", "deploy-reviewed-artifacts.py")
request = module("release_request", "check-publication-request.py")
translations = module("release_translations", "translations.py")

# Fixture build jobs and the platform each one builds. The tests use their own set,
# independent of .circleci/config.yml, which is the plugin's only list of build jobs.
TARGETS = {
    "build-debian-x86_64-trixie": ("debian-x86_64", "13", "x86_64"),
    "build-flatpak-aarch64-24.08": ("flatpak-aarch64", "24.08", "aarch64"),
    "build-msvc-wx32-2022": ("msvc-wx32", "10.0.20348", "x86"),
    "build-macos-universal": ("darwin-wx32", "14.3.1", "arm64;x86_64"),
}
PROFILE = prepare.profile_for("production")
VERSION = "1.0.30.1"


def library_for(job):
    target = TARGETS[job][0]
    if target.startswith("msvc"):
        return PROFILE["package"] + ".dll"
    return "lib" + PROFILE["package"] + (".dylib" if target.startswith("darwin") else ".so")


class Publication(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def pair(self, job, version=VERSION, embedded=False, package=None, xml_name=None, languages=None):
        """A raw build output: tarball (no metadata.xml unless embedded) and XML."""
        package = package or PROFILE["package"]
        directory = self.root / "artifacts" / job / "package"
        directory.mkdir(parents=True)
        archive = directory / f"{package}-{version}-{job}.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            for name, data in [("lib/" + library_for(job), b"original library bytes"),
                               ("share/nested/data.png", b"original data bytes"),
                               *((f"share/locale/{language}/LC_MESSAGES/opencpn-{package}.mo", b"mo") for language in
                                 (translations.languages() if languages is None else languages))]:
                item = tarfile.TarInfo(name)
                item.size = len(data)
                output.addfile(item, io.BytesIO(data))
        metadata = directory / (xml_name or archive.name[:-7] + ".xml")
        root = ET.Element("plugin", version="1")
        target = TARGETS[job]
        fields = {"name": PROFILE["name"], "version": version, "api-version": "1.18",
                  "summary": "summary", "source": PROFILE["source"],
                  "target": target[0], "target-version": target[1], "target-arch": target[2],
                  "tarball-url": "--pkg_repo--/--name--/--version--/--filename--",
                  "info-url": "https://opencpn.org/"}
        for name, value in fields.items():
            ET.SubElement(root, name).text = f" {value} "
        ET.ElementTree(root).write(metadata)
        if embedded:
            embed.embed(archive, metadata, archive)
        return directory, archive, metadata

    def matrix(self):
        for job in TARGETS:
            self.pair(job)
        output = self.root / "publication"
        prepare.prepare(self.root / "artifacts", output, "abcdef1" * 5 + "abcde", "42", "production", jobs=TARGETS)
        return output

    def test_production_resolves_every_url_to_the_prod_repository_and_preserves_payload(self):
        output = self.matrix()
        manifest = json.loads((output / "publication.json").read_text())
        self.assertEqual(manifest["repository"], PROFILE["repository"])
        self.assertEqual(len(manifest["inputs"]), len(TARGETS))
        self.assertEqual(len(manifest["uploads"]), 2 * len(TARGETS))
        for archive in output.glob("*.tar.gz"):
            with tarfile.open(archive) as package:
                metadata = ET.fromstring(package.extractfile("metadata.xml").read())
                self.assertEqual(metadata.findtext("name").strip(), PROFILE["name"])
                url = metadata.findtext("tarball-url").strip()
                self.assertTrue(url.startswith(f"https://dl.cloudsmith.io/public/{PROFILE['repository']}/raw/names/"))
                self.assertTrue(url.endswith("/versions/" + VERSION + "+42.abcdef1/" + archive.name))
                self.assertEqual(package.extractfile("share/nested/data.png").read(), b"original data bytes")

    def test_cloudsmith_names_are_the_build_xml_file_names(self):
        output = self.matrix()
        manifest = json.loads((output / "publication.json").read_text())
        names = {item["name"] for item in manifest["uploads"]}
        expected = set()
        for job in TARGETS:
            stem = f"{PROFILE['package']}-{VERSION}-{job}"
            expected |= {stem + "-metadata", stem + "-tarball"}
        self.assertEqual(names, expected)

    def test_three_part_version_is_accepted(self):
        directory, _, _ = self.pair(sorted(TARGETS)[0], version="1.2.3")
        self.assertEqual(prepare.inspect_pair(directory, "production")[2], "1.2.3")

    def test_other_plugin_cannot_be_staged(self):
        directory, _, _ = self.pair(sorted(TARGETS)[0], package="other_pi")
        with self.assertRaisesRegex(ValueError, "Wrong archive identity"):
            prepare.inspect_pair(directory, "production")

    def test_two_jobs_publishing_the_same_platform_are_rejected(self):
        jobs = sorted(TARGETS)
        for job in jobs:
            self.pair(job)
        metadata = next((self.root / "artifacts" / jobs[1] / "package").glob("*.xml"))
        root = ET.parse(metadata).getroot()
        for field, value in zip(("target", "target-version", "target-arch"), TARGETS[jobs[0]]):
            root.find(field).text = value
        ET.ElementTree(root).write(metadata)
        with self.assertRaisesRegex(ValueError, "two build jobs publish the same target"):
            prepare.prepare(self.root / "artifacts", self.root / "publication", "abcdef1", "42", "production",
                            jobs=TARGETS)

    def test_build_jobs_come_from_the_circleci_config(self):
        try:
            import yaml  # noqa: F401
        except ImportError:
            self.skipTest("PyYAML not installed")
        jobs = prepare.release_build_jobs()
        self.assertTrue(jobs)
        self.assertTrue(all(job.startswith("build-") for job in jobs))

    def test_xml_named_differently_from_its_tarball_is_paired(self):
        # Builds from an older template name the Flatpak tarball differently from
        # its XML (<pkg>-<v>-aarch64_flatpak-24.08.tar.gz); still paired by version.
        job = sorted(TARGETS)[0]
        directory, archive, metadata = self.pair(job, xml_name=f"{PROFILE['package']}-{VERSION}-other-name.xml")
        self.assertEqual(prepare.inspect_pair(directory, "production")[0], archive)

    def test_embedded_identity_must_match_external_metadata(self):
        directory, archive, metadata = self.pair(sorted(TARGETS)[0], embedded=True)
        root = ET.parse(metadata).getroot()
        root.find("source").text = "https://github.com/someone-else/plugin"
        ET.ElementTree(root).write(metadata)
        with self.assertRaises(ValueError):
            prepare.inspect_pair(directory, "production")
        root.find("source").text = PROFILE["source"]
        root.find("target-version").text = "0"
        ET.ElementTree(root).write(metadata)
        with self.assertRaises(ValueError):
            prepare.inspect_pair(directory, "production")

    def test_package_without_its_translations_is_rejected(self):
        po = self.root / "po"
        po.mkdir()
        for language in ("de_DE", "fr_FR"):
            (po / f"{language}.po").touch()
        unix = [f"pkg/share/locale/{language}/LC_MESSAGES/opencpn-x.mo" for language in ("de_DE", "fr_FR")]
        mac = [f"OpenCPN.app/Contents/Resources/{language}.lproj/opencpn-x.mo" for language in ("de_DE", "fr_FR")]
        self.assertIsNone(translations.problem(unix, po))
        self.assertIsNone(translations.problem(mac, po))
        self.assertIn("no translations", translations.problem(["pkg/plugins/x.dll"], po))
        self.assertIn("fr_FR", translations.problem(unix[:1], po))
        self.assertIsNone(translations.problem([], self.root / "no-po"))
        if translations.languages():
            directory, _, _ = self.pair("build-msvc-wx32-2022", languages=[])
            with self.assertRaisesRegex(ValueError, "no translations"):
                prepare.inspect_pair(directory, "production")

    def test_incomplete_matrix_is_rejected(self):
        for job in sorted(TARGETS)[1:]:
            self.pair(job)
        with self.assertRaisesRegex(ValueError, "Incomplete/unexpected matrix"):
            prepare.prepare(self.root / "artifacts", self.root / "publication", "abcdef1", "42", "production",
                            jobs=TARGETS)
        self.assertFalse((self.root / "publication").exists())

    def test_unknown_channel_fails_before_invoking_cloudsmith(self):
        output = self.matrix()
        with patch.object(deploy.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "Unknown publication channel"):
                deploy.upload(output, "xweather-alpha")
            run.assert_not_called()

    def test_changed_last_file_prevents_every_upload(self):
        output = self.matrix()
        manifest = json.loads((output / "publication.json").read_text())
        Path(manifest["uploads"][-1]["file"]).write_bytes(b"changed after preparation")
        with patch.object(deploy.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "changed"):
                deploy.upload(output, "production")
            run.assert_not_called()

    def cloudsmith_fake(self, fail_upload=None, existing=None, fail_delete=False):
        calls = []

        def run(arguments, **_):
            calls.append(arguments)
            command = arguments[1]
            if command == "list":
                # Like Cloudsmith: a plain name search also returns near misses,
                # and an earlier build of the same plugin version has another
                # build number in its version string.
                name = arguments[arguments.index("-q") + 1].removeprefix("name:")
                data = [{"name": name + "-legacy", "version": "1.0.0+1.0000000"}]
                if name == existing:
                    data.append({"name": name, "version": VERSION + "+41.1234567"})
                return subprocess.CompletedProcess(arguments, 0, json.dumps({"data": data}), "")
            if command == "delete":
                return subprocess.CompletedProcess(arguments, 1 if fail_delete else 0, "", "")
            if "--dry-run" in arguments:
                return subprocess.CompletedProcess(arguments, 0, "OK\n", "")
            name = arguments[arguments.index("--name") + 1]
            uploads = sum(1 for call in calls if call[1] == "push" and "--dry-run" not in call)
            created = f"Created: {PROFILE['repository']}/{name[-20:]}-{uploads} (perm{uploads})\n"
            return subprocess.CompletedProcess(arguments, 1 if uploads == fail_upload else 0, created, "")
        return run, calls

    def test_upload_commands_use_only_the_production_repository(self):
        output = self.matrix()
        files = 2 * len(TARGETS)
        fake, calls = self.cloudsmith_fake()
        with patch.dict(deploy.os.environ, {"CLOUDSMITH_API_KEY": "test-fixture"}), \
                patch.object(deploy.subprocess, "run", side_effect=fake):
            deploy.upload(output, "production")
        uploads = [call for call in calls if call[1] == "push" and "--dry-run" not in call]
        self.assertEqual(len(uploads), files)
        self.assertEqual(len(calls), 3 * files)   # existence checks, upload checks, uploads
        for call in calls:
            self.assertIn(PROFILE["repository"], " ".join(call))
        for call in uploads:
            self.assertIn("--no-republish", call)
        self.assertEqual(len(json.loads((output / "published.json").read_text())), files)

    def test_nothing_uploads_until_every_file_passes_preflight(self):
        output = self.matrix()
        manifest = json.loads((output / "publication.json").read_text())
        fake, calls = self.cloudsmith_fake(existing=manifest["uploads"][-1]["name"])
        with patch.dict(deploy.os.environ, {"CLOUDSMITH_API_KEY": "test-fixture"}), \
                patch.object(deploy.subprocess, "run", side_effect=fake):
            with self.assertRaisesRegex(ValueError, "already published in .* as .*\\+41.1234567; nothing uploaded"):
                deploy.upload(output, "production")
        self.assertFalse([call for call in calls if call[1] == "push" and "--dry-run" not in call])

    def test_failed_upload_rolls_back_every_package_it_created(self):
        output = self.matrix()
        fake, calls = self.cloudsmith_fake(fail_upload=5)
        with patch.dict(deploy.os.environ, {"CLOUDSMITH_API_KEY": "test-fixture"}), \
                patch.object(deploy.subprocess, "run", side_effect=fake):
            with self.assertRaisesRegex(RuntimeError, "rolled back all 5 packages"):
                deploy.upload(output, "production")
        deletes = [call[2] for call in calls if call[1] == "delete"]
        self.assertEqual(len(deletes), 5)
        self.assertTrue(all(target.startswith(PROFILE["repository"] + "/") for target in deletes))
        self.assertFalse((output / "published.json").exists())
        self.assertEqual(len(json.loads((output / "rollback.json").read_text())["deleted"]), 5)

    def test_failed_rollback_names_packages_to_delete_by_hand(self):
        output = self.matrix()
        fake, _ = self.cloudsmith_fake(fail_upload=3, fail_delete=True)
        with patch.dict(deploy.os.environ, {"CLOUDSMITH_API_KEY": "test-fixture"}), \
                patch.object(deploy.subprocess, "run", side_effect=fake):
            with self.assertRaisesRegex(RuntimeError, "could NOT be rolled back.*perm1"):
                deploy.upload(output, "production")

    def test_dry_run_needs_no_credentials_and_never_calls_cloudsmith(self):
        output = self.matrix()
        with patch.dict(deploy.os.environ, {}, clear=True), patch.object(deploy.subprocess, "run") as run:
            deploy.upload(output, "production", dry_run=True)
            run.assert_not_called()


class ReleaseRequest(unittest.TestCase):
    def setUp(self):
        self.repository = PROFILE["source"].rsplit("/", 1)[-1]

    def test_production_request_from_master(self):
        with redirect_stdout(io.StringIO()):
            request.check("production", "master", self.repository)

    def test_production_request_on_another_branch_or_repository_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "master"):
            request.check("production", "pull/714", self.repository)
        with self.assertRaisesRegex(ValueError, "master"):
            request.check("production", "master", "other_pi")


if __name__ == "__main__":
    unittest.main()
