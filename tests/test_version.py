"""One version number, written once in wotlkbuddy/__init__.py."""
from pathlib import Path
import re

import wotlkbuddy

ROOT = Path(__file__).resolve().parents[1]


def test_version_is_pre_release_semver():
    assert re.fullmatch(r'0\.\d+\.\d+', wotlkbuddy.__version__)


def test_addon_toc_matches_package_version():
    toc = (ROOT / 'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.toc').read_text(encoding='utf-8')
    assert re.search(r'^## Version: (\S+)$', toc, re.M).group(1) == wotlkbuddy.__version__


def test_pyproject_reads_the_version_from_the_package():
    text = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'dynamic = ["version"]' in text
    assert 'version = {attr = "wotlkbuddy.__version__"}' in text
    assert not re.search(r'^version\s*=\s*"', text, re.M)
