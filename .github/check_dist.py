"""Check the two installed wheels against the repository and optional release tag."""

from importlib.metadata import distribution
from pathlib import Path
import re
import sys
import tomllib


def check(tag: str = "") -> None:
    license_text = Path("LICENSE").read_bytes()
    versions = set()
    for name in ("hlm-ng", "hlm-models"):
        project = Path("packages", name)
        metadata = tomllib.loads((project / "pyproject.toml").read_text())["project"]
        wheel = distribution(name)
        if wheel.version != metadata["version"]:
            raise SystemExit(f"{name} wheel version differs from source")
        versions.add(wheel.version)
        if wheel.metadata.get("License-Expression") != "GPL-3.0-only":
            raise SystemExit(f"Unexpected {name} license")
        licenses = [f for f in wheel.files or [] if f.name == "LICENSE"]
        if len(licenses) != 1 or licenses[0].read_binary() != license_text:
            raise SystemExit(f"{name} must include a copy of the repository license")

    if len(versions) != 1:
        raise SystemExit("Both packages must have the same version")
    version = versions.pop()
    if f'version: "{version}"' not in Path("CITATION.cff").read_text().splitlines():
        raise SystemExit("Update CITATION.cff to match the package version")
    if tag and (tag != f"v{version}" or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)):
        raise SystemExit(f"Expected a stable vX.Y.Z tag matching package version {version}")


if __name__ == "__main__":
    check(*sys.argv[1:])
