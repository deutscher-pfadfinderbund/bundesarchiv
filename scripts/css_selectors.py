"""Score the stylesheets' selectors and list their knobs: a number to watch, not a gate.

Usage: uv run python scripts/css_selectors.py [REF]      (REF: a git ref; default the working tree)

Reads the four component and page stylesheets (tokens.css sets the roles and selects nothing worth
scoring) and prints their size, the number of selectors, the total score, its histogram and the
highest-scoring selectors; then every custom property set outside tokens.css with its setters
(stylesheets + templates) and readers (`var()` in all five stylesheets + templates); then the
classes the four sheets style that the markup (templates, Python and JS outside the demo pages)
names once or never, each with the declarations its rules hold. A name the markup builds at
run time (a ledger cell's key, htmx's own classes) counts 0.

A selector scores 1 per compound, +1 per :not(), :is(), :where(), attribute test and sibling
combinator, +2 per :has(). Inside such an argument every compound after its first counts as well.
A nested rule is scored as the selector it resolves to.
"""

import bisect
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = "src/bundesarchiv/app/web/static"
TEMPLATES = "src/bundesarchiv/app/web/templates"
SRC = "src/bundesarchiv"
SHEETS = ("components.css", "layouts.css", "forms.css", "detail.css")
TOKENS = "tokens.css"
TOP = 15

#: The functional pseudo-classes that take a selector list, and what each adds to the score.
SELECTOR_ARGS = {"is": 1, "where": 1, "not": 1, "has": 2}
_SET = re.compile(r"(?<![\w-])(--[\w-]+)\s*:")
_READ = re.compile(r"var\(\s*(--[\w-]+)")
_CLASS = re.compile(r"\.(-?[_a-zA-Z][\w-]*)")
#: A class attribute, a className assignment or a classList call, with its quoted value.
_CLASS_ATTR = re.compile(r"""(?:class(?:Name)?\s*=|classList\.\w+\()\s*(["'])(.*?)\1""", re.DOTALL)
_OPEN, _CLOSE = "([{", ")]}"


@dataclass(frozen=True)
class Rule:
    selectors: tuple[str, ...]
    line: int
    declarations: tuple[tuple[str, str], ...]


def _string_end(text: str, i: int) -> int:
    """The index after the string that opens at ``text[i]``."""
    quote, i = text[i], i + 1
    while i < len(text) and text[i] != quote:
        i += 2 if text[i] == "\\" else 1
    return i + 1


def _close(text: str, i: int) -> int:
    """The index of the bracket that closes the one at ``text[i]``."""
    depth = 0
    while i < len(text):
        if text[i] in "\"'":
            i = _string_end(text, i)
            continue
        depth += (text[i] in _OPEN) - (text[i] in _CLOSE)
        if depth == 0:
            return i
        i += 1
    return len(text)


def split_top(text: str, at: str) -> list[str]:
    """``text`` split at ``at`` outside brackets and strings, each part stripped, empties dropped."""
    parts, start, i = [], 0, 0
    while i < len(text):
        if text[i] in "\"'":
            i = _string_end(text, i)
        elif text[i] in _OPEN:
            i = _close(text, i) + 1
        else:
            if text[i] == at:
                parts.append(text[start:i])
                start = i + 1
            i += 1
    parts.append(text[start:])
    return [" ".join(part.split()) for part in parts if part.strip()]


def strip_comments(css: str) -> str:
    """``css`` with every comment blanked to spaces, its newlines kept, so a line stays a line."""
    out, i = [], 0
    while i < len(css):
        if css.startswith("/*", i):
            end = css.find("*/", i + 2)
            end = len(css) if end < 0 else end + 2
            out.append(re.sub(r"[^\n]", " ", css[i:end]))
        elif css[i] in "\"'":
            end = _string_end(css, i)
            out.append(css[i:end])
        else:
            end = i + 1
            out.append(css[i])
        i = end
    return "".join(out)


def _resolve(prelude: str, parents: tuple[str, ...]) -> tuple[str, ...]:
    own = split_top(prelude, ",")
    if not parents:
        return tuple(own)
    return tuple(
        selector.replace("&", parent) if "&" in selector else f"{parent} {selector}"
        for parent in parents
        for selector in own
    )


def parse(css: str) -> list[Rule]:
    """The style rules of a stylesheet, nested ones resolved, each at its prelude's line."""
    text = strip_comments(css)
    lines = [0] + [m.end() for m in re.finditer("\n", text)]
    rules: list[Rule] = []

    def block(start: int, end: int, parents: tuple[str, ...]) -> list[tuple[str, str]]:
        """Append the style rules between ``start`` and ``end``; return the declarations that sit
        directly in this block (an at-rule's belong to the rule around it)."""
        declarations: list[tuple[str, str]] = []
        i = start
        while i < end:
            k = i
            while k < end and text[k] not in "{;":
                if text[k] in "\"'":
                    k = _string_end(text, k)
                elif text[k] in "([":
                    k = _close(text, k) + 1
                else:
                    k += 1
            chunk = text[i:k].strip()
            if k < end and text[k] == "{":
                close = _close(text, k)
                if chunk.startswith("@"):
                    declarations += block(k + 1, close, parents)
                else:
                    selectors = _resolve(chunk, parents)
                    line = bisect.bisect_right(lines, k - len(text[i:k].lstrip()))
                    rules.append(Rule(selectors, line, tuple(block(k + 1, close, selectors))))
                i = close + 1
            else:
                if parents and ":" in chunk and not chunk.startswith("@"):
                    prop, value = chunk.split(":", 1)
                    declarations.append((prop.strip(), " ".join(value.split())))
                i = k + 1
        return declarations

    block(0, len(text), ())
    return sorted(rules, key=lambda rule: rule.line)


def _pseudo(selector: str, i: int) -> tuple[int, int]:
    """(the index after, what it scores) of the pseudo-class or -element at ``selector[i]``."""
    colons = 2 if selector.startswith("::", i) else 1
    i += colons
    name_start = i
    while i < len(selector) and (selector[i].isalnum() or selector[i] in "-_"):
        i += 1
    if i == len(selector) or selector[i] != "(":
        return i, 0
    close = _close(selector, i)
    name = selector[name_start:i]
    if colons == 2 or name not in SELECTOR_ARGS:
        return close + 1, 0
    points = SELECTOR_ARGS[name]
    for arg in split_top(selector[i + 1 : close], ","):
        compounds, extra = _complex(arg)
        points += max(compounds - 1, 0) + extra
    return close + 1, points


def _complex(selector: str) -> tuple[int, int]:
    """(compounds, everything else that scores) of one complex or relative selector."""
    compounds = extra = 0
    in_compound = False
    i = 0
    while i < len(selector):
        char = selector[i]
        if char in " \t\n>+~":
            extra += char in "+~"
            in_compound = False
            i += 1
            continue
        if not in_compound:
            compounds, in_compound = compounds + 1, True
        if char == "[":
            extra += 1
            i = _close(selector, i) + 1
        elif char == ":":
            i, points = _pseudo(selector, i)
            extra += points
        elif char in "\"'":
            i = _string_end(selector, i)
        else:
            i += 1
    return compounds, extra


def score(selector: str) -> int:
    compounds, extra = _complex(selector)
    return compounds + extra


def classes(selector: str) -> set[str]:
    """The class names a selector names; an attribute test's value names none."""
    return set(_CLASS.findall(re.sub(r"\[[^\]]*\]", "", selector)))


def class_uses(text: str) -> Counter[str]:
    """How often each word stands in a class attribute, className or classList call of ``text``."""
    return Counter(
        word for match in _CLASS_ATTR.finditer(text) for word in re.findall(r"[\w-]+", match[2])
    )


def _markup(path: str) -> bool:
    """A file whose class names count as uses: a template, our Python or JS, never a demo page."""
    if "_demo" in path or path.endswith(".min.js"):
        return False
    return path.endswith((".html", ".py", ".js"))


def _sources(ref: str | None) -> tuple[dict[str, str], list[str], list[str]]:
    """The five stylesheets by name, the templates' texts and the markup's texts (``_markup``),
    from the tree or from ``ref``."""

    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603 — fixed command
            ["git", *args],  # noqa: S607
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    if ref is None:
        sheets = {name: (ROOT / STATIC / name).read_text() for name in (*SHEETS, TOKENS)}
        paths = sorted(str(path.relative_to(ROOT)) for path in (ROOT / SRC).rglob("*"))
        texts = {path: (ROOT / path).read_text() for path in paths if path.endswith(_TEXTS)}
    else:
        sheets = {name: git("show", f"{ref}:{STATIC}/{name}") for name in (*SHEETS, TOKENS)}
        paths = git("ls-tree", "-r", "--name-only", ref, "--", SRC).split()
        texts = {path: git("show", f"{ref}:{path}") for path in paths if path.endswith(_TEXTS)}
    templates = [text for path, text in texts.items() if path.startswith(TEMPLATES)]
    return sheets, templates, [text for path, text in texts.items() if _markup(path)]


_TEXTS = (".html", ".py", ".js")


def main(argv: list[str]) -> int:
    ref = argv[0] if argv else None
    sheets, templates, markup = _sources(ref)
    scored: list[tuple[int, str, int, str]] = []
    settings: Counter[str] = Counter()
    styled: Counter[str] = Counter()
    declarations = 0
    for name in SHEETS:
        for rule in parse(sheets[name]):
            scored += [(score(s), name, rule.line, s) for s in rule.selectors]
            declarations += len(rule.declarations)
            styled.update(
                dict.fromkeys(set().union(*map(classes, rule.selectors)), len(rule.declarations))
            )
            settings.update(prop for prop, _value in rule.declarations if prop.startswith("--"))
    template_text = "\n".join(templates)
    template_sets = Counter(_SET.findall(template_text))
    css_reads = Counter(_READ.findall("\n".join(strip_comments(css) for css in sheets.values())))
    template_reads = Counter(_READ.findall(template_text))

    total = sum(points for points, *_rest in scored)
    print(f"{ref or 'working tree'}: {', '.join(SHEETS)}")
    print(
        f"lines {sum(sheets[name].count(chr(10)) for name in SHEETS)}  declarations {declarations}"
        f"  custom-property settings {sum(settings.values())}"
    )
    print(
        f"selectors {len(scored)}  total score {total}"
        f"  scoring 5+ {sum(points >= 5 for points, *_rest in scored)}"
    )
    print("\nhistogram (score: selectors)")
    for points, count in sorted(Counter(points for points, *_rest in scored).items()):
        print(f"{points:>4}: {count:>4} {'#' * -(-count // 5)}")
    print(f"\nthe {TOP} highest")
    for points, name, line, selector in sorted(scored, key=lambda s: (-s[0], s[1], s[2]))[:TOP]:
        print(f"{points:>4}  {name}:{line}  {selector}")
    print("\nknobs set outside tokens.css (setters css+templates, readers css+templates)")
    for knob in sorted(settings.keys() | template_sets.keys()):
        print(
            f"  {knob:<28} set {settings[knob]}+{template_sets[knob]}"
            f"  read {css_reads[knob]}+{template_reads[knob]}"
        )
    uses = sum((class_uses(text) for text in markup), Counter())
    rare = sorted((uses[name], name) for name in styled if uses[name] <= 1)
    print(f"\nclasses styled {len(styled)}, named once or never in the markup {len(rare)}")
    print("(uses outside the demo pages, declarations its rules hold)")
    for count, name in rare:
        print(f"  .{name:<28} uses {count}  declarations {styled[name]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
