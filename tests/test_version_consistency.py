"""Keep the package and frontend versions in sync for release tags.

`release.yml` refuses to publish when the tag, `crc_checker.__version__` and
`frontend/package.json` disagree; checking the latter two here means drift is
caught in normal PR CI instead of at tag time.
"""

import json
from pathlib import Path

import crc_checker

ROOT = Path(__file__).resolve().parent.parent


def _read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def test_frontend_package_version_matches_package():
    """frontend/package.json tracks the Python package version."""
    assert _read_json("frontend/package.json")["version"] == crc_checker.__version__


def test_frontend_lockfile_versions_match_package():
    """Both top-level versions in package-lock.json match as well."""
    lock = _read_json("frontend/package-lock.json")
    assert lock["version"] == crc_checker.__version__
    assert lock["packages"][""]["version"] == crc_checker.__version__
