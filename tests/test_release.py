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


def test_a_folder_with_an_arabic_name(tmp_path, monkeypatch):
    """On Windows, Tesseract cannot open such a folder, so its name must never be given to it."""
    import shutil
    import subprocess

    import cv2
    import numpy as np

    from hawaltlak.reader import ocr

    folder = tmp_path / "حوّلتلك" / "tessdata"
    shutil.copytree(ocr.data_dir(), folder)
    monkeypatch.setenv("HAWALTLAK_TESSDATA", str(folder))
    real, given = subprocess.run, []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: (given.append(cmd[1:]), real(cmd, **k))[1])
    img = np.full((120, 520, 3), 255, np.uint8)
    cv2.putText(img, "123456", (30, 85), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (0, 0, 0), 6, cv2.LINE_AA)
    ocr.data_dir.cache_clear()
    try:
        assert ocr.data_dir() == str(folder.resolve())
        assert "123456" in ocr.run(img).replace(" ", "")
    finally:
        ocr.data_dir.cache_clear()
    assert given and all(x.isascii() for cmd in given for x in cmd)
