"""``scripts/gallery_diff.py``: a differing style fingerprint fails the run only when asked, and a
class name is no part of what a fingerprint compares."""

import json
from pathlib import Path

import pytest
from PIL import Image
from scripts import gallery_diff


@pytest.mark.parametrize(
    ("tree_line", "fail_on_style_diff", "exit_code"),
    [
        ("BODY|color:#000", False, 0),
        ("BODY|color:#000", True, 0),
        ("BODY|color:#111", False, 0),
        ("BODY|color:#111", True, 1),
        ("BODY.reclassed|color:#000", True, 0),
        ("MAIN|color:#000", True, 1),
        ("BODY::before|color:#000", True, 1),
    ],
)
def test_a_differing_fingerprint_fails_only_with_the_flag(
    tmp_path: Path, tree_line: str, fail_on_style_diff: bool, exit_code: int
) -> None:
    ref, tree = tmp_path / "ref", tmp_path / "tree"
    for gallery, line in ((ref, "BODY|color:#000"), (tree, tree_line)):
        gallery.mkdir()
        Image.new("RGB", (1, 1)).save(gallery / "start.light.390.png")
        fingerprint = {"rest": [line], "forced": [line]}
        (gallery / "start.light.390.styles.json").write_text(json.dumps(fingerprint))

    assert gallery_diff.compare(ref, tree, fail_on_style_diff=fail_on_style_diff) == exit_code
