"""Gallery before/after: render a git ref and the working tree, pixel-diff the two galleries.

Usage: mise run test:gallery-diff [-- REF] [--fail-on-style-diff]      (REF defaults to main)

The ref is checked out into a throwaway worktree under var/ (removed afterwards), both trees render
with `pytest -m gallery`, and every PNG that is changed, new (only in the tree) or missing (only in
the ref) is reported, then every computed-style fingerprint that differs (an element's class names
are a label, not compared). Exits 1 on any PNG difference; with --fail-on-style-diff, on any
fingerprint difference too.

The ref's render is cached under var/gallery-diff/ref-cache/<commit>-pw<playwright>: a commit renders
the same with the same browser build, so every diff against one main renders it once. Only the
KEEP most recently used renders stay.
"""

import argparse
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
from itertools import zip_longest
from pathlib import Path

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "var" / "gallery-diff"
CACHE = WORK / "ref-cache"
KEEP = 3


def render(cwd: Path, out: Path) -> None:
    shutil.rmtree(out, ignore_errors=True)
    env = {**os.environ, "BUNDESARCHIV_GALLERY_DIR": str(out)}
    print(f"rendering {cwd} -> {out}", flush=True)
    cmd = ["uv", "run", "pytest", "-m", "gallery", "-p", "playwright", "-s", "-q"]
    if "pytest-xdist" in (cwd / "uv.lock").read_text():  # a ref from before xdist renders serially
        cmd += ["-n", "auto"]
    subprocess.run(cmd, cwd=cwd, env=env, check=True)  # noqa: S603 — fixed command


def computed(line: str) -> str:
    """A fingerprint line as compared: tag, pseudo-element and values. Its class names are only a
    label: a consolidation that moves a look onto a new class must not count as a change."""
    head, _, values = line.partition("|")
    return re.sub(r"\.[^.:]*", "", head) + "|" + values


def compare(ref: Path, tree: Path, *, fail_on_style_diff: bool = False) -> int:
    names = sorted({p.name for p in (*ref.glob("*.png"), *tree.glob("*.png"))})
    bad = 0
    for name in names:
        a, b = ref / name, tree / name
        if not a.exists():
            verdict = "new"
        elif not b.exists():
            verdict = "missing"
        else:
            with Image.open(a) as ia, Image.open(b) as ib:
                same = (
                    ia.size == ib.size
                    and ImageChops.difference(ia.convert("RGB"), ib.convert("RGB")).getbbox()
                    is None
                )
            verdict = "identical" if same else "changed"
        bad += verdict != "identical"
        if verdict != "identical":
            print(f"{verdict:9} {name}")
    print(f"{len(names)} PNGs, {bad} differ")
    # Computed styles (tests/e2e/_styles.py): a change may move a value without moving a pixel. A
    # ref rendered before the fingerprint existed has none.
    styles = sorted(p.name for p in tree.glob("*.styles.json") if (ref / p.name).exists())
    moved = []
    for name in styles:
        ref_lines, tree_lines = (json.loads((side / name).read_text()) for side in (ref, tree))
        differ = [
            (a, b)
            for key in ("rest", "forced")
            for a, b in zip_longest(ref_lines[key], tree_lines[key], fillvalue="")
            if computed(a) != computed(b)
        ]
        if differ:
            moved.append(name)
            first = " -> ".join(line.partition("|")[0] for line in differ[0])
            print(f"styles    {name}  ({len(differ)} lines, first {first})")
    print(f"{len(styles)} style fingerprints, {len(moved)} differ")
    return int(bad > 0 or (fail_on_style_diff and bool(moved)))


def git(*args: str, check: bool = True) -> str:
    done = subprocess.run(  # noqa: S603 — fixed command
        ["git", *args],  # noqa: S607
        cwd=ROOT,
        check=check,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def ref_render(ref: str) -> Path:
    """The ref's gallery, rendered once per commit and browser build."""
    sha = git("rev-parse", "--verify", f"{ref}^{{commit}}")
    cached = CACHE / f"{sha}-pw{importlib.metadata.version('playwright')}"
    if not cached.exists():
        # Named after this checkout: the test database is named after the directory (tests/conftest.py),
        # so two worktrees diffing at once must not share one.
        checkout = WORK / f"checkout-{ROOT.name}"
        git("worktree", "prune")
        git("worktree", "add", "--detach", "--force", str(checkout), sha)
        try:
            render(checkout, WORK / "ref-partial")
        finally:
            git("worktree", "remove", "--force", str(checkout), check=False)
        cached.parent.mkdir(parents=True, exist_ok=True)
        (WORK / "ref-partial").rename(cached)  # only a finished render enters the cache
    else:
        print(f"reusing {cached.name}", flush=True)
    cached.touch()
    for stale in sorted(CACHE.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[KEEP:]:
        shutil.rmtree(stale)
    return cached


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ref", nargs="?", default="main")
    parser.add_argument("--fail-on-style-diff", action="store_true")
    args = parser.parse_args(argv)
    shutil.rmtree(WORK / "ref", ignore_errors=True)  # the uncached layout's leftover
    ref = ref_render(args.ref)
    render(ROOT, WORK / "tree")
    return compare(ref, WORK / "tree", fail_on_style_diff=args.fail_on_style_diff)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
