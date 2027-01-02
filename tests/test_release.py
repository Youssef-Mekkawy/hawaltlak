"""The release stays safe and can be built again with the same parts."""
import os
import re
import runpy
from pathlib import Path

import pytest

import hawaltlak
from hawaltlak.store import Store

ROOT = Path(__file__).resolve().parents[1]


def test_a_changed_language_file_is_refused(tmp_path):
    tool = runpy.run_path(str(ROOT / "tools" / "get_languages.py"))
    with pytest.raises(SystemExit):
        tool["get"](tmp_path / "t", lambda url: b"something else")
    assert not list((tmp_path / "t").iterdir())


@pytest.mark.skipif(os.name != "posix", reason="Windows folders of a user are already private")
def test_the_data_folder_is_private(tmp_path):
    (tmp_path / "data").mkdir(mode=0o755)  # as an older version made it
    Store(tmp_path / "data").close()
    assert (tmp_path / "data").stat().st_mode & 0o777 == 0o700


def test_versions():
    project = (ROOT / "pyproject.toml").read_text("utf-8")
    assert f'version = "{hawaltlak.__version__}"' in project
    lock = (ROOT / "packaging" / "requirements.lock").read_text("utf-8").lower()
    for name in re.findall(r'"([a-z0-9-]+)(?:\[[a-z0-9,]+\])?>=', project.split("[project]")[1]):
        assert re.search(rf"^{name}==", lock, re.M), name
    for used in re.findall(r"uses: \S+@(\S+)", (ROOT / ".github/workflows/build.yml").read_text("utf-8")):
        assert re.fullmatch(r"[0-9a-f]{40}", used)
