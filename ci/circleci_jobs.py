"""The build jobs of a workflow, read from .circleci/config.yml.

.circleci/config.yml is the only list of build jobs. A build job is a job whose
steps include deploy-code, the step that leaves a package for publication. Matrix
entries are expanded the way CircleCI expands them, so the names are the job
names CircleCI shows (CIRCLE_JOB).

Needs PyYAML (python3 -m pip install --user PyYAML).
"""
from pathlib import Path
import re

CONFIG = Path(__file__).resolve().parents[1] / ".circleci" / "config.yml"


def load(config=CONFIG):
    import yaml
    return yaml.safe_load(Path(config).read_text(encoding="utf-8"))


def matrix_instances(job, options):
    """Expand one workflow entry into (name, options) per matrix combination."""
    options = dict(options)
    matrix = options.pop("matrix", None)
    if not matrix:
        yield options.get("name", job), options
        return
    if matrix.get("exclude"):
        raise ValueError(f"{job}: matrix exclude is not supported")
    combos = [{}]
    for param, values in matrix["parameters"].items():
        combos = [dict(combo, **{param: str(value)}) for combo in combos for value in values]
    for combo in combos:
        name = options.get("name", "-".join([job, *combo.values()]))
        for param, value in combo.items():
            name = re.sub(r"<<\s*matrix\." + re.escape(param) + r"\s*>>", value, name)
        yield name, dict(options, name=name, **combo)


def workflow_jobs(workflow):
    """{job name: options} of a workflow, matrices expanded, requires resolved."""
    jobs, groups = {}, {}
    for entry in workflow["jobs"]:
        job, options = (entry, {}) if isinstance(entry, str) else next(iter(entry.items()))
        for name, instance in matrix_instances(job, dict(options or {}, job=job)):
            if name in jobs:
                raise ValueError(f"duplicate job {name}")
            jobs[name] = instance
            groups.setdefault(job, []).append(name)
    # As in CircleCI, requiring a matrix job by its job name requires every instance.
    for options in jobs.values():
        if "requires" in options:
            options["requires"] = [name for required in options["requires"]
                                   for name in (groups.get(required, [required])
                                                if required not in jobs else [required])]
    return jobs


def is_build(config, job):
    if job not in config["jobs"]:   # an approval step, or an orb job
        return False
    steps = config["jobs"][job].get("steps", [])
    return any(step == "deploy-code" or (isinstance(step, dict) and "deploy-code" in step)
               for step in steps)


def build_jobs(workflow, config=None):
    """The names of the build jobs a workflow runs, e.g. build-debian-x86_64-trixie."""
    config = config if isinstance(config, dict) else load(config or CONFIG)
    return {name for name, options in workflow_jobs(config["workflows"][workflow]).items()
            if is_build(config, options["job"])}


if __name__ == "__main__":
    import sys
    for name in sorted(build_jobs(sys.argv[1] if len(sys.argv) > 1 else "release")):
        print(name)
