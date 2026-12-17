#!/usr/bin/env python3
"""Check that a built tarball holds every translation the plugin has.

Usage: translations.py PACKAGE.tar.gz [...]

The build compiles each po/<language>.po to opencpn-<package>.mo in
share/locale/<language>/LC_MESSAGES (macOS: Resources/<language>.lproj). When CMake
finds no msgfmt it skips all of them without an error, and the package works but is
in English only. Both release checks call this: publish_stage.py (alpha, beta) and
prepare-alpha-artifacts.py (master). A plugin with no po/*.po files always passes.
"""
import sys
import tarfile
from pathlib import Path, PurePosixPath

PO_DIR = Path(__file__).resolve().parents[1] / "po"


def languages(po_dir=PO_DIR):
    # As CMake's get_filename_component(NAME_WE): the name up to its first dot.
    return sorted({path.name.split(".")[0] for path in Path(po_dir).glob("*.po")})


def missing(names, po_dir=PO_DIR):
    """The languages in po/ that have no .mo file among these tarball member names."""
    found = set()
    for name in names:
        path = PurePosixPath(name)
        if path.suffix == ".mo":
            found.update(part.removesuffix(".lproj") for part in path.parts[:-1])
    return [language for language in languages(po_dir) if language not in found]


def problem(names, po_dir=PO_DIR):
    """What is wrong with the tarball's translations, or None."""
    absent = missing(names, po_dir)
    if not absent:
        return None
    total = len(languages(po_dir))
    if len(absent) == total:
        return f"no translations: none of the {total} po/*.po languages has a .mo file (msgfmt not found by the build?)"
    return f"translations missing for {len(absent)} of {total} languages: {', '.join(absent)}"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: translations.py PACKAGE.tar.gz [...]")
    failed = False
    for argument in sys.argv[1:]:
        with tarfile.open(argument, "r:gz") as package:
            error = problem(package.getnames())
        print(f"{Path(argument).name}: {error or 'translations ok'}")
        failed = failed or bool(error)
    sys.exit(1 if failed else 0)
