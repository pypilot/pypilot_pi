"""Exercise the catalogue schema on finished external/embedded package pairs.

From weather_routing_pi's ci/tests/test_catalogue_metadata.py, without its check
of weather_routing_pi's own CMake Windows branch.
"""
import importlib.util
import io
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).parents[2]
spec = importlib.util.spec_from_file_location('catalogue_validator', ROOT / 'ci/validate-catalogue-packages.py')
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


def metadata(target='msvc-64', build_target='msvc'):
    root = ET.Element('plugin', version='1')
    for key, value in [('name', 'Testplugin'), ('version', '1.0.30.1'), ('release', '0'),
                       ('summary', 'Test plugin'), ('api-version', '1.18'),
                       ('open-source', 'yes'), ('author', 'Team'),
                       ('source', 'https://github.com/rgleason/testplugin_pi'),
                       ('description', 'Test plugin'), ('target', target),
                       ('build-target', build_target), ('target-version', '10'),
                       ('target-arch', 'x86_64'),
                       ('tarball-url', 'https://example.test/plugin.tar.gz')]:
        ET.SubElement(root, key).text = value
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


@unittest.skipUnless(shutil.which('xmllint'), 'Offline publication gate requires xmllint')
class CatalogueMetadata(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def pair(self, external, embedded=None):
        (self.root / 'plugin.xml').write_bytes(external)
        with tarfile.open(self.root / 'plugin.tar.gz', 'w:gz') as archive:
            data = embedded if embedded is not None else external
            member = tarfile.TarInfo('./metadata.xml')
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))

    def test_correct_windows64_pair_passes(self):
        self.pair(metadata())
        validator.validate(self.root)

    def test_windows64_build_target_regression_is_rejected(self):
        self.pair(metadata(build_target='msvc-64'))
        with self.assertRaisesRegex(ValueError, 'schema validation'):
            validator.validate(self.root)

    def test_unsupported_windows64_target_is_rejected(self):
        self.pair(metadata(target='msvc-wx32-x64'))
        with self.assertRaisesRegex(ValueError, 'schema validation'):
            validator.validate(self.root)

    def test_fixing_only_external_xml_does_not_pass(self):
        self.pair(metadata(), metadata(build_target='msvc-64'))
        with self.assertRaisesRegex(ValueError, 'schema validation'):
            validator.validate(self.root)

    def test_schema_valid_but_different_embedded_source_is_rejected(self):
        self.pair(metadata(), metadata().replace(b'rgleason', b'someone'))
        with self.assertRaisesRegex(ValueError, 'metadata differ'):
            validator.validate(self.root)


if __name__ == '__main__':
    unittest.main()
