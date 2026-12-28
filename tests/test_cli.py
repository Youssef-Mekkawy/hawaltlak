import subprocess
import sys
from pathlib import Path

import cv2
from fake import draw
from openpyxl import load_workbook

ROOT = Path(__file__).parents[1]


def test_command_reports_every_picture(tmp_path):
    """Runs the real command in a new process, the way a person does."""
    folder = tmp_path / "صور التحويلات"
    folder.mkdir()
    for name, img in (("a", draw()), ("b", draw()), ("c", draw(date="", reference="", amount="500"))):
        (folder / f"{name}.png").write_bytes(cv2.imencode(".png", img)[1].tobytes())
    (folder / "broken.png").write_bytes(b"not a picture")
    code = f"import sys; sys.path.insert(0, {str(ROOT)!r}); import runpy; sys.argv = ['hawaltlak', {str(folder)!r}]; runpy.run_module('hawaltlak', run_name='__main__')"
    p = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0, p.stderr
    assert "4 pictures: 1 added, 1 repeated, 1 needs checking, 1 could not be read" in p.stdout
    sheet = load_workbook(next((tmp_path / "data").glob("*.xlsx"))).active
    assert sheet.max_row == 5
    assert sheet["E2"].value == "100200300459"  # still text, no lost digits


def test_wrong_path_is_explained(tmp_path, capsys):
    from hawaltlak.cli import main
    assert main([str(tmp_path / "nothing here")]) == 1
    assert "Not found" in capsys.readouterr().out


def test_self_test_of_the_installed_app(capsys):
    from hawaltlak.cli import main
    assert main(["--check"]) == 0
    assert "OK" in capsys.readouterr().out
