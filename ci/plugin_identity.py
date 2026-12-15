"""The plugin's identity for the release scripts, derived the way the CMake build
derives it, so the prod release can never disagree with the alpha/beta builds.

  package     PACKAGE + "_pi" (cmake/PluginSetup.cmake: PACKAGE_NAME)
  name        COMMON_NAME (the XML <name>, cmake/in-files/plugin.xml.in)
  repository  CLOUDSMITH_USER/CLOUDSMITH_BASE_REPOSITORY-PROD
              (cmake/in-files/cloudsmith-upload.sh.in: PROD_REPO)
  source      https://github.com/<owner>/<repo> (the XML <source>): on CircleCI
              CIRCLE_PROJECT_USERNAME/CIRCLE_PROJECT_REPONAME, elsewhere the git
              remote, as cmake/PluginConfigure.cmake does

All values except source are read from the top-level set() calls in CMakeLists.txt.
A variable set more than once to different values is refused rather than guessed.
"""
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CMAKELISTS = ROOT / "CMakeLists.txt"
SET = re.compile(r'^\s*set\s*\(\s*(\w+)\s+(?:"([^"]*)"|([^\s)"]+))', re.IGNORECASE)


def cmake_variables(path=CMAKELISTS):
    """Uncommented set(NAME value) lines of CMakeLists.txt, ${...} expanded."""
    found = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        match = SET.match(line)
        if match:
            value = match[2] if match[2] is not None else match[3]
            found.setdefault(match[1], set()).add(value)
    variables = {}
    for name, values in found.items():
        if len(values) == 1:
            variables[name] = values.pop()
    for name, value in variables.items():
        variables[name] = re.sub(r"\$\{(\w+)\}", lambda m: variables.get(m[1], m[0]), value)
    for name, values in found.items():
        if name not in variables:
            variables[name] = None  # ambiguous: several different values
    return variables


def required(variables, name):
    value = variables.get(name)
    if not value:
        state = "is set to different values" if name in variables else "is not set"
        raise ValueError(f"CMakeLists.txt: {name} {state}; the release needs exactly one value")
    return value


def git_repository():
    """owner/repo, as cmake/PluginConfigure.cmake finds it."""
    if os.environ.get("CIRCLECI"):
        owner, repo = os.environ.get("CIRCLE_PROJECT_USERNAME"), os.environ.get("CIRCLE_PROJECT_REPONAME")
        if owner and repo:
            return f"{owner}/{repo}"
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    upstream = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    url = git("remote", "get-url", upstream.split("/", 1)[0] if "/" in upstream else "origin")
    match = re.search(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/?$", url)
    if not match:
        raise ValueError(f"Cannot find the GitHub repository from the git remote {url!r}")
    return match[1]


def identity(path=CMAKELISTS):
    variables = cmake_variables(path)
    package = required(variables, "PACKAGE")
    repository = git_repository()
    # Unset: the git repository name, as cmake/PluginConfigure.cmake does.
    base = (required(variables, "CLOUDSMITH_BASE_REPOSITORY") if "CLOUDSMITH_BASE_REPOSITORY" in variables
            else repository.rsplit("/", 1)[-1])
    return {
        "package": package if "_pi" in package else package + "_pi",
        "name": required(variables, "COMMON_NAME"),
        "repository": f"{required(variables, 'CLOUDSMITH_USER')}/{base}-{required(variables, 'PROD')}",
        "source": f"https://github.com/{repository}",
    }


if __name__ == "__main__":
    import json
    print(json.dumps(identity(), indent=2))
