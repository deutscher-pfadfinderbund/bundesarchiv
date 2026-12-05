"""``scripts/gallery_diff.py``: a differing style fingerprint fails the run only when asked."""

import json
from pathlib import Path

import pytest
from PIL import Image
from scripts import gallery_diff


@pytest.mark.parametrize(
    ("tree_ink", "fail_on_style_diff", "exit_code"),
    [("#000", False, 0), ("#000", True, 0), ("#111", False, 0), ("#111", True, 1)],
)
def test_a_differing_fingerprint_fails_only_with_the_flag(
    tmp_path: Path, tree_ink: str, fail_on_style_diff: bool, exit_code: int
) -> None:
    ref, tree = tmp_path / "ref", tmp_path / "tree"
    for gallery, ink in ((ref, "#000"), (tree, tree_ink)):
        gallery.mkdir()
        Image.new("RGB", (1, 1)).save(gallery / "start.light.390.png")
        fingerprint = {"rest": [f"BODY|color:{ink}"], "forced": [f"BODY|color:{ink}"]}
        (gallery / "start.light.390.styles.json").write_text(json.dumps(fingerprint))

    assert gallery_diff.compare(ref, tree, fail_on_style_diff=fail_on_style_diff) == exit_code
