"""Design lint: the lintable subset (section E) of ``docs/design/design-review-law.md`` over the prod
stylesheets. The parser is a brace tracker for our own CSS formatting: one ``{`` per block
opener."""

import itertools
import re
from collections import Counter
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from tests.app.web._design_system import COMPONENT, LAYOUT, contract, link, project

from bundesarchiv.app.web import bulk, components_demo

STATIC = Path(__file__).resolve().parents[3] / "src" / "bundesarchiv" / "app" / "web" / "static"

#: Every prod stylesheet; tokens.css is the ONLY file allowed to write color literals.
STYLESHEETS = ("tokens.css", "components.css", "layouts.css", "forms.css", "detail.css")

#: Register row 5 — red. Selectors that license var(--error), each matched as a whole class
#: (`.conflict-notice` does not license `.conflict-notice-head`).
ERROR_LICENSED = (
    ".error",  # a field error's message (the register's `.field-error`)
    '[aria-invalid="true"]',  # the doubled edge of an invalid control
    ".conflict-notice",  # the edit forms' conflict notice: its heavy rule...
    ".conflict-notice-head",  # ...and its subhead
    ".danger",  # the context on every action that deletes for good
)

Decl = tuple[str, str, str, int, bool]  # (selector stack, property, cleaned line, lineno, comment)
#: (selector stack including it, raw condition, lineno, has-comment). Separate from Decl so the
#: literal rules also see conditions.
AtRule = tuple[str, str, int, bool]


class Rule(NamedTuple):
    stack: str  # the enclosing at-rules and style rules
    selectors: str  # the rule's own selector list, as written
    resolved: str  # the same list with a nesting parent's selector put in for `&`
    lineno: int
    properties: list[str]  # the properties the rule itself declares


def _resolve(parent: str | None, selectors: str) -> str:
    """A nested rule's selector list as a plain one: `&` becomes `:is(parent)`."""
    if parent is None:
        return selectors
    return ", ".join(
        part.replace("&", f":is({parent})") if "&" in part else f":is({parent}) {part}"
        for part in _split_top(selectors, ",")
    )


def _parse(css: str) -> tuple[list[Decl], list[AtRule], list[Rule]]:
    """Declarations and at-rules keep whether their line had a comment (the C5 exemption)."""
    decls: list[Decl] = []
    at_rules: list[AtRule] = []
    rules: list[Rule] = []
    stack: list[str] = []
    owners: list[Rule | None] = []  # per stack entry: the innermost style rule at that depth
    pending: list[str] = []  # selector lines accumulated until their opening brace
    in_comment = False
    in_value = False  # inside a declaration whose value wraps onto further lines
    for lineno, raw in enumerate(css.splitlines(), start=1):
        line = raw
        had_comment = "/*" in line or in_comment
        if in_comment:
            if "*/" not in line:
                continue
            line = line.split("*/", 1)[1]
            in_comment = False
        line = re.sub(r"/\*.*?\*/", "", line)
        if "/*" in line:
            line = line.split("/*", 1)[0]
            in_comment = True
        line = line.strip()
        if not line:
            continue
        if in_value:
            in_value = not line.endswith(";")
            continue
        if line.endswith("{"):
            pending.append(line[:-1].strip())
            opener = " ".join(p for p in pending if p)
            owner = owners[-1] if owners else None
            if opener.startswith("@"):
                at_rules.append((" ".join([*stack, opener]), opener, lineno, had_comment))
            else:
                parent = owner.resolved if owner else None
                owner = Rule(" ".join(stack), opener, _resolve(parent, opener), lineno, [])
                rules.append(owner)
            stack.append(opener)
            owners.append(owner)
            pending = []
            continue
        if line == "}":
            if stack:
                stack.pop()
                owners.pop()
            continue
        # A declaration is `property:` then whitespace or the line end; `a:hover,` and a wrapped
        # `.chooser:has(…)` are selector lines, as is anything else outside a value.
        match = re.match(r"([-a-zA-Z_][-\w]*)\s*:(?:\s|$)", line)
        if match and stack:
            decls.append((" ".join(stack), match.group(1), line, lineno, had_comment))
            if owners[-1]:
                owners[-1].properties.append(match.group(1))
            in_value = not line.endswith(";")
            continue
        if not line.endswith(";"):  # a `;` line here is a statement at-rule (`@layer a, b;`)
            pending.append(line)
    return decls, at_rules, rules


def _declarations(css: str) -> list[Decl]:
    return _parse(css)[0]


def _all_declarations() -> dict[str, list[Decl]]:
    return {name: _declarations((STATIC / name).read_text()) for name in STYLESHEETS}


def _all_at_rules() -> dict[str, list[AtRule]]:
    return {name: _parse((STATIC / name).read_text())[1] for name in STYLESHEETS}


def test_every_prod_stylesheet_is_linted() -> None:
    # STYLESHEETS is hand-written: a new stylesheet would escape every rule silently
    on_disk = {path.name for path in STATIC.glob("*.css")}
    assert set(STYLESHEETS) == on_disk, (
        f"stylesheets on disk but not linted = {sorted(on_disk - set(STYLESHEETS))}, "
        f"linted but absent = {sorted(set(STYLESHEETS) - on_disk)}"
    )


_COLOR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|rgba|hsl|hsla|oklch|oklab|lab|lch)\(")

#: Named colors are raw colors too (themability law). A closed list, not a "looks like a color word"
#: heuristic, which would flag `cover`, `solid` or `dashed`.
_CSS_NAMED_COLORS = frozenset(
    {
        "aliceblue",
        "antiquewhite",
        "aqua",
        "aquamarine",
        "azure",
        "beige",
        "bisque",
        "black",
        "blanchedalmond",
        "blue",
        "blueviolet",
        "brown",
        "burlywood",
        "cadetblue",
        "chartreuse",
        "chocolate",
        "coral",
        "cornflowerblue",
        "cornsilk",
        "crimson",
        "cyan",
        "darkblue",
        "darkcyan",
        "darkgoldenrod",
        "darkgray",
        "darkgreen",
        "darkgrey",
        "darkkhaki",
        "darkmagenta",
        "darkolivegreen",
        "darkorange",
        "darkorchid",
        "darkred",
        "darksalmon",
        "darkseagreen",
        "darkslateblue",
        "darkslategray",
        "darkslategrey",
        "darkturquoise",
        "darkviolet",
        "deeppink",
        "deepskyblue",
        "dimgray",
        "dimgrey",
        "dodgerblue",
        "firebrick",
        "floralwhite",
        "forestgreen",
        "fuchsia",
        "gainsboro",
        "ghostwhite",
        "gold",
        "goldenrod",
        "gray",
        "green",
        "greenyellow",
        "grey",
        "honeydew",
        "hotpink",
        "indianred",
        "indigo",
        "ivory",
        "khaki",
        "lavender",
        "lavenderblush",
        "lawngreen",
        "lemonchiffon",
        "lightblue",
        "lightcoral",
        "lightcyan",
        "lightgoldenrodyellow",
        "lightgray",
        "lightgreen",
        "lightgrey",
        "lightpink",
        "lightsalmon",
        "lightseagreen",
        "lightskyblue",
        "lightslategray",
        "lightslategrey",
        "lightsteelblue",
        "lightyellow",
        "lime",
        "limegreen",
        "linen",
        "magenta",
        "maroon",
        "mediumaquamarine",
        "mediumblue",
        "mediumorchid",
        "mediumpurple",
        "mediumseagreen",
        "mediumslateblue",
        "mediumspringgreen",
        "mediumturquoise",
        "mediumvioletred",
        "midnightblue",
        "mintcream",
        "mistyrose",
        "moccasin",
        "navajowhite",
        "navy",
        "oldlace",
        "olive",
        "olivedrab",
        "orange",
        "orangered",
        "orchid",
        "palegoldenrod",
        "palegreen",
        "paleturquoise",
        "palevioletred",
        "papayawhip",
        "peachpuff",
        "peru",
        "pink",
        "plum",
        "powderblue",
        "purple",
        "rebeccapurple",
        "red",
        "rosybrown",
        "royalblue",
        "saddlebrown",
        "salmon",
        "sandybrown",
        "seagreen",
        "seashell",
        "sienna",
        "silver",
        "skyblue",
        "slateblue",
        "slategray",
        "slategrey",
        "snow",
        "springgreen",
        "steelblue",
        "tan",
        "teal",
        "thistle",
        "tomato",
        "turquoise",
        "violet",
        "wheat",
        "white",
        "whitesmoke",
        "yellow",
        "yellowgreen",
    }
)

#: The color KEYWORDS legitimately in use, which are not raw colors: they resolve against the role
#: layer or against the cascade, so a retint still reaches them (themability law).
_LICENSED_COLOR_KEYWORDS = frozenset(
    {"currentcolor", "transparent", "inherit", "initial", "unset", "revert", "none"}
)


def _value_words(raw: str) -> set[str]:
    """The bare identifiers of a declaration's VALUE, lowercased. `var()` contents are dropped (a role
    token is the licensed shape, and the loud-role rule owns which roles go where), as are quoted
    strings (`content: " · Fehler"` is copy, not a value) and the property name itself."""
    value = raw.split(":", 1)[1] if ":" in raw else raw
    value = re.sub(r"\"[^\"]*\"|'[^']*'", "", value)
    value = re.sub(r"var\([^)]*\)", "", value)
    return {word.lower() for word in re.findall(r"[A-Za-z][A-Za-z-]*", value)}


def test_no_raw_colors_outside_tokens() -> None:
    offenders = []
    for name, decls in _all_declarations().items():
        if name == "tokens.css":
            continue
        for _sel, _prop, raw, lineno, _comment in decls:
            # color-mix over ROLES is licensed ("the only color functions are var() over roles and
            # color-mix() OVER roles"); any absolute color function/hex is not.
            candidate = re.sub(r"color-mix\([^)]*\)", "", raw)
            if _COLOR_LITERAL.search(candidate):
                offenders.append(f"{name}:{lineno}: {raw.strip()}")
            named = (_value_words(raw) & _CSS_NAMED_COLORS) - _LICENSED_COLOR_KEYWORDS
            if named:
                offenders.append(f"{name}:{lineno}: named color {sorted(named)} — {raw.strip()}")
    assert not offenders, "raw color literal in component CSS (roles only):\n" + "\n".join(
        offenders
    )


#: The one licensed shadow (register row 5, law E): the inset that doubles an invalid control's edge.
SHADOW_LICENSED = '[aria-invalid="true"]'
SHADOW_VALUE = "box-shadow: inset 0 0 0 var(--line-width) var(--error);"


def _shadow_offenders(decls: list[Decl]) -> list[int]:
    return [
        lineno
        for sel, prop, raw, lineno, _comment in decls
        if prop == "box-shadow"
        and not (_licensed(sel, (SHADOW_LICENSED,)) and raw.strip() == SHADOW_VALUE)
    ]


def test_no_box_shadow() -> None:
    offenders = [
        f"{name}:{lineno}"
        for name, decls in _all_declarations().items()
        for lineno in _shadow_offenders(decls)
    ]
    assert not offenders, "box-shadow (register rows 8/12: flat):\n" + "\n".join(offenders)


def test_the_invalid_edge_is_the_only_shadow_licensed() -> None:
    planted = """@layer components {
  .field :is(input, select)[aria-invalid="true"] {
    box-shadow: inset 0 0 0 var(--line-width) var(--error);
  }
  .field [aria-invalid="true"] {
    box-shadow: inset 0 0 0 2px var(--error);
  }
  .panel {
    box-shadow: inset 0 0 0 var(--line-width) var(--error);
  }
}
"""
    assert _shadow_offenders(_declarations(planted)) == [6, 9]


def test_square_corners() -> None:
    offenders = [
        f"{name}:{lineno}: {sel} -> {raw.strip()}"
        for name, decls in _all_declarations().items()
        for sel, prop, raw, lineno, _comment in decls
        if prop == "corner-shape"
        or (prop == "border-radius" and raw.strip() != "border-radius: 0;")
    ]
    assert not offenders, "a corner that is not square (register row 1 retired):\n" + "\n".join(
        offenders
    )


def _licensed(selector: str, allowlist: tuple[str, ...]) -> bool:
    """An entry matches as a whole: never as the prefix of a longer class (`.conflict-notice-head`)."""
    return any(re.search(rf"{re.escape(lic)}(?![-\w])", selector) for lic in allowlist)


def test_error_only_in_licensed_selectors() -> None:
    offenders = [
        f"{name}:{lineno} {sel}: {raw.strip()}"
        for name, decls in _all_declarations().items()
        if name != "tokens.css"  # the token layer defines the role
        for sel, _prop, raw, lineno, _comment in decls
        if "var(--error)" in raw and not _licensed(sel, ERROR_LICENSED)
    ]
    assert not offenders, "--error outside register row 5's selectors:\n" + "\n".join(offenders)


def test_no_margin_on_component_roots() -> None:
    # Law C4. .visually-hidden is exempt: its -1px margin is the sr-only clip.
    offenders = []
    for name, decls in _all_declarations().items():
        for sel, prop, raw, lineno, _comment in decls:
            if "@layer components" not in sel or ".visually-hidden" in sel:
                continue
            subject = sel.split("@layer components", 1)[1].strip()
            if re.fullmatch(r"\.[a-z][-\w]*", subject) and re.fullmatch(
                r"margin(-top|-right|-bottom|-left|-block.*|-inline.*)?", prop
            ):
                offenders.append(f"{name}:{lineno}: {subject} -> {raw.strip()}")
    assert not offenders, "external margin on a component root (law C4):\n" + "\n".join(offenders)


_PX_REM = re.compile(r"\b(?:0*[1-9]\d*(?:\.\d+)?|0?\.\d+)(?:px|rem)\b")


def test_bare_dimension_literals_are_named_or_commented() -> None:
    # Law C5, at-rule conditions included (C9).
    offenders = []
    for name, decls in _all_declarations().items():
        if name == "tokens.css":
            continue
        for sel, prop, raw, lineno, comment in decls:
            if prop.startswith("--"):
                continue  # a named local dimension (law C3) — the naming IS the exemption
            if comment:
                continue  # comment-exempted per C5
            if _PX_REM.search(raw):
                offenders.append(f"{name}:{lineno}: {sel} -> {raw.strip()}")
    for name, at_rules in _all_at_rules().items():
        if name == "tokens.css":
            continue
        for _sel, condition, lineno, comment in at_rules:
            if comment:
                continue  # comment-exempted per C5, same rule as any other structural literal
            if _PX_REM.search(condition):
                offenders.append(f"{name}:{lineno}: [at-rule] {condition}")
    assert not offenders, "bare px/rem literal (law C5 — token, name, or comment):\n" + "\n".join(
        offenders
    )


def _component_roots() -> tuple[str, ...]:
    """The Root column of design-system.md's component inventory — the one list of components."""
    return tuple(row.root for row in components_demo.inventory("Component inventory"))


def _split_top(selector: str, at: str) -> list[str]:
    """Split at the characters in ``at`` outside any ()/[] — a selector list at ",", a complex
    selector at its combinators."""
    parts, depth, current = [], 0, ""
    for char in selector:
        depth += (char in "([") - (char in ")]")
        if depth == 0 and char in at:
            parts.append(current)
            current = ""
        else:
            current += char
    return [part.strip() for part in [*parts, current] if part.strip()]


def _compounds(complex_selector: str) -> list[str]:
    return _split_top(complex_selector, " >+~")


def _combinators(complex_selector: str) -> list[str]:
    """The combinator after each compound but the last: " ", ">", "+" or "~". A relative
    selector's leading combinator (`:has(> x)`) follows no compound, so it is not one of them."""
    found: list[str] = []
    depth, pending = 0, None
    for char in complex_selector.strip(" >+~"):
        depth += (char in "([") - (char in ")]")
        if depth == 0 and char in " >+~":
            pending = char if pending in (None, " ") else pending
            continue
        if pending is not None:
            found.append(pending)
            pending = None
    return found


def _names_root(compound: str, roots: tuple[str, ...]) -> bool:
    """The compound selects a root itself, or through an :is()/:where() argument whose subject does.
    :has()/:not() arguments select other elements, so they never make the compound a root."""
    depths = itertools.accumulate((c == "(") - (c == ")") for c in compound)
    own = "".join(c for c, depth in zip(compound, depths, strict=True) if depth == 0)
    if any(re.search(re.escape(root) + r"(?![-\w])", own) for root in roots):
        return True
    return any(
        _names_root(_compounds(arg)[-1], roots)
        for args in _pseudo_args(compound, ("is", "where"))
        for arg in _split_top(args, ",")
    )


def _pseudo_args(compound: str, names: tuple[str, ...]) -> list[str]:
    found = []
    for match in re.finditer(r":([-\w]+)\(", compound):
        depth, start = 1, match.end()
        end = start
        while depth:
            depth += (compound[end] == "(") - (compound[end] == ")")
            end += 1
        if match.group(1) in names:
            found.append(compound[start : end - 1])
    return found


_SECTION_HEAD = re.compile(r"/\* (?:----|====)")


def _reach(complex_selector: str, own: tuple[str, ...], foreign: tuple[str, ...]) -> str | None:
    """ "past" when the selector continues past a foreign root, "root" when it selects one. What
    precedes the section's own root is the context its component sits in (law C2)."""
    compounds, combinators = _compounds(complex_selector), _combinators(complex_selector)
    mine = [i for i, compound in enumerate(compounds) if _names_root(compound, own)]
    start = mine[-1] if mine else 0
    compounds, combinators = compounds[start:], combinators[start:]
    # a sibling combinator leaves the root's subtree; a child or descendant one enters it
    if any(
        _names_root(compound, foreign) and combinator in " >"
        for compound, combinator in zip(compounds, combinators, strict=False)
    ):
        return "past"
    nested = (
        _reach(arg, own, foreign)
        for compound in compounds
        for args in _pseudo_args(compound, ("is", "where", "has", "not"))
        for arg in _split_top(args, ",")
    )
    if "past" in nested:
        return "past"
    return "root" if _names_root(compounds[-1], foreign) else None


def _reaches(complex_selector: str, roots: tuple[str, ...]) -> bool:
    """The selector selects only a root or elements inside one: some compound names a root, itself
    or in every argument of an :is()/:where(), and only child or descendant combinators follow it."""
    compounds, combinators = _compounds(complex_selector), _combinators(complex_selector)
    return any(
        all(combinator in " >" for combinator in combinators[i:])
        and (
            _names_root(compound, roots)
            or any(
                all(_reaches(arg, roots) for arg in _split_top(args, ","))
                for args in _pseudo_args(compound, ("is", "where"))
            )
        )
        for i, compound in enumerate(compounds)
    )


@pytest.mark.parametrize(
    ("selector", "reach"),
    [
        (".pairs:has(> .remove)", None),
        (".pairs:has(+ .field > span)", "past"),
    ],
)
def test_a_relative_selector_reaches_from_its_anchor(selector: str, reach: str | None) -> None:
    assert _reach(selector, (".pairs",), (".remove", ".field")) == reach


@pytest.mark.parametrize(
    ("selector", "reaches"),
    [
        (".menu li > a", True),
        (":is(.menu li > button.link, .pane header > a)", True),
        (":where(.menu li > a, body > header)", False),
        (".menu + p", False),
        ("body:has(.menu)", False),
        (".skip:not(:focus)", False),
    ],
)
def test_a_selector_reaches_a_root_it_selects_or_enters(selector: str, reaches: bool) -> None:
    assert _reaches(selector, (".menu", ".pane")) is reaches


#: What a rule outside a component's own section may set on it (law C1): where it sits and the
#: size of its slot. Its public knobs and role tokens are always allowed; its private `--_` knobs
#: are resolved in its own section (C3).
PLACEMENT = re.compile(
    r"(margin|inset)(-[-\w]+)?|top|right|bottom|left|order|(align|justify|place)-self"
    r"|grid-(area|row|column)(-[-\w]+)?|flex(-grow|-shrink|-basis)?"
    r"|(min-|max-)?(width|height|inline-size|block-size)|position-anchor"
)


def _section_heads(css: str) -> list[tuple[int, str]]:
    """(lineno, text after the dashes) of each section head, in order."""
    return [
        (lineno, _SECTION_HEAD.split(raw, 1)[1].strip(" -="))
        for lineno, raw in enumerate(css.splitlines(), start=1)
        if _SECTION_HEAD.search(raw)
    ]


def _heads_of(section: str) -> tuple[str, list[int]]:
    """A CSS section cell -> (its stylesheet, the head linenos there whose text starts with the
    section's name). Exactly one is the section."""
    quoted, name = section.split(" ", 1)
    sheet = quoted.strip("`")
    return sheet, [
        lineno
        for lineno, text in _section_heads((STATIC / sheet).read_text())
        if re.match(rf"{re.escape(name)}(?![-\w])", text, re.IGNORECASE)
    ]


def _component_heads() -> dict[str, tuple[str, list[int]]]:
    return {
        row.root: _heads_of(row.section)
        for row in components_demo.inventory("Component inventory")
        if row.section != "none"
    }


def _family_heads() -> dict[components_demo.FamilyRow, tuple[str, list[int]]]:
    return {row: _heads_of(row.section) for row in components_demo.families()}


def test_every_component_and_family_names_its_one_css_section() -> None:
    named = {**_component_heads(), **{f"family {f.name}": h for f, h in _family_heads().items()}}
    unresolved = [
        f"{key}: {sheet} has {len(heads)} matching section heads"
        for key, (sheet, heads) in named.items()
        if len(heads) != 1
    ]
    assert not unresolved, "the inventory's CSS section column:\n" + "\n".join(unresolved)


def _own_sections() -> dict[tuple[str, int], tuple[str, ...]]:
    """(stylesheet, head lineno) -> the roots whose own section it is."""
    owned: dict[tuple[str, int], tuple[str, ...]] = {}
    for root, (sheet, heads) in _component_heads().items():
        for head in heads[:1]:
            owned[(sheet, head)] = (*owned.get((sheet, head), ()), root)
    return owned


def test_every_family_member_is_an_inventory_root() -> None:
    roots = set(_component_roots())
    bad = [
        f"{family.name}: {', '.join(sorted(set(family.members) - roots))}"
        for family in components_demo.families()
        if not roots.issuperset(family.members)
    ]
    assert not bad, "a family member without a component inventory row:\n" + "\n".join(bad)


def _family_sections() -> dict[tuple[str, int], tuple[str, ...]]:
    """(stylesheet, head lineno) -> the member roots of the family whose section it is."""
    return {
        (sheet, head): family.members
        for family, (sheet, heads) in _family_heads().items()
        for head in heads[:1]
    }


def test_outside_its_section_a_component_is_only_placed_and_knobbed() -> None:
    # Only a selector that NAMES a root is seen: `.column :is(input, …)` would reach into `.field`
    # without naming it.
    # A family section (component rule 4) may set anything on its members, and selects nothing else.
    roots = _component_roots()
    owned = _own_sections()
    families = _family_sections()
    found = []
    for name in STYLESHEETS:
        css = (STATIC / name).read_text()
        heads = [lineno for lineno, _text in _section_heads(css)]
        for rule in _parse(css)[2]:
            section = max((head for head in heads if head < rule.lineno), default=0)
            members = families.get((name, section), ())
            own = (*owned.get((name, section), ()), *members)
            foreign = tuple(root for root in roots if root not in own)
            looks = [
                p
                for p in rule.properties
                if p.startswith("--_") or not (p.startswith("--") or PLACEMENT.fullmatch(p))
            ]
            for complex_selector in _split_top(rule.resolved, ","):
                reach = _reach(complex_selector, own, foreign)
                if members and (reach or not _reaches(complex_selector, members)):
                    found.append(
                        f"{name}:{rule.lineno}: {' '.join(complex_selector.split())} — a family "
                        "section selects a non-member"
                    )
                elif reach == "past" or (reach == "root" and looks):
                    what = "selects inside" if reach == "past" else f"sets {', '.join(looks)} on"
                    found.append(
                        f"{name}:{rule.lineno}: {' '.join(complex_selector.split())} — {what} a component"
                    )
    assert not found, (
        "outside its own section a component is only placed and knobbed (law C1/C3):\n"
        + "\n".join(found)
    )


_PRIVATE_DECL = re.compile(r"^\s*(--_[\w-]+)\s*:")
_CUSTOM_DECL = re.compile(r"^\s*--[\w-]+\s*:")
_KNOB_WITH_FALLBACK = re.compile(r"var\(\s*(--(?!_)[\w-]+)\s*,")


def _sectioned_statements(css: str) -> list[tuple[int, int, str]]:
    """(section, lineno, statement without comments): a declaration wrapped over lines is one
    statement, at its first line; a `/* ----` or `/* ====` head opens a section."""
    stripped = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group().count("\n"), css, flags=re.DOTALL)
    heads = list(itertools.accumulate(bool(_SECTION_HEAD.search(raw)) for raw in css.splitlines()))
    statements: list[tuple[int, int, str]] = []
    start: tuple[int, int] | None = None
    parts: list[str] = []
    for i, line in enumerate(stripped.splitlines()):
        if not line.strip():
            continue
        if start is None:
            start = (heads[i], i + 1)
        parts.append(line.strip())
        if line.rstrip().endswith((";", "{", "}")):
            statements.append((start[0], start[1], " ".join(parts)))
            start, parts = None, []
    return statements


def test_a_private_knob_is_declared_in_its_own_section() -> None:
    # Law C3: a component resolves each knob once, into a `--_name` at the top of its section.
    # Reading a `--_name` the section never declares reads one some other component resolved.
    offenders = []
    for name in STYLESHEETS:
        lines = _sectioned_statements((STATIC / name).read_text())
        declared = {
            (section, m.group(1)) for section, _n, line in lines if (m := _PRIVATE_DECL.match(line))
        }
        offenders += [
            f"{name}:{lineno}: {private}"
            for section, lineno, line in lines
            for private in re.findall(r"var\(\s*(--_[\w-]+)", line)
            if (section, private) not in declared
        ]
    assert not offenders, "a --_name read without its section's declaration (C3):\n" + "\n".join(
        offenders
    )


def test_a_public_knob_is_read_only_where_it_is_resolved() -> None:
    # Law C3: a knob has one default per component. One declaration reads it in place with its
    # fallback; two or more read the `--_` name its one `--_` line resolved. A second fallback is a
    # second default, and a bare read skips the default.
    # Handing the knob on to another knob (`--a: var(--b)`) is a parent setting a knob.
    lines = [
        (name, section, lineno, line)
        for name in STYLESHEETS
        for section, lineno, line in _sectioned_statements((STATIC / name).read_text())
    ]
    fallback_reads = Counter(
        (name, section, knob)
        for name, section, _n, line in lines
        for knob in _KNOB_WITH_FALLBACK.findall(line)
    )
    knobs = {knob for _f, _s, knob in fallback_reads}
    offenders = [
        f"{name}:{lineno}: {line.strip()}"
        for name, section, lineno, line in lines
        if not _PRIVATE_DECL.match(line)
        and (
            any(
                fallback_reads[name, section, knob] > 1
                for knob in _KNOB_WITH_FALLBACK.findall(line)
            )
            or (
                not _CUSTOM_DECL.match(line)
                and any(re.search(rf"var\(\s*{knob}\s*\)", line) for knob in knobs)
            )
        )
    ]
    assert not offenders, (
        "a public knob with two defaults, or read without one (C3): resolve it once on a --_ line:\n"
        + "\n".join(offenders)
    )


_PUBLIC_DECL = re.compile(r"^\s*(--(?!_)[\w-]+)\s*:")
_SCRIPT_SET = re.compile(r"""setProperty\(\s*["'](--[\w-]+)["']""")
_STYLE_ATTR = re.compile(r'\bstyle="([^"]*)"')
_INLINE_SET = re.compile(r"(?:^|;)\s*(--[\w-]+)\s*:")
TEMPLATES = STATIC.parent / "templates"


def test_every_public_knob_has_a_setter() -> None:
    # Law C3: a knob is earned by a second value in use. One that no rule, no script and no
    # template's style attribute sets is its fallback under another name.
    lines = [
        (name, lineno, line)
        for name in STYLESHEETS
        for _s, lineno, line in _sectioned_statements((STATIC / name).read_text())
    ]
    set_somewhere = (
        {m.group(1) for _f, _n, line in lines if (m := _PUBLIC_DECL.match(line))}
        | {
            knob
            for script in STATIC.glob("*.js")
            for knob in _SCRIPT_SET.findall(script.read_text())
        }
        | {
            knob
            for template in TEMPLATES.rglob("*.html")
            for style in _STYLE_ATTR.findall(template.read_text())
            for knob in _INLINE_SET.findall(style)
        }
    )
    offenders = [
        f"{name}:{lineno}: {knob}"
        for name, lineno, line in lines
        for knob in _KNOB_WITH_FALLBACK.findall(line)
        if knob not in set_somewhere
    ]
    assert not offenders, (
        "a knob no rule sets (C3): delete it and write its value where it was read:\n"
        + "\n".join(offenders)
    )


COMPONENT_TEMPLATES = TEMPLATES / "components"


def test_every_component_template_has_an_inventory_row() -> None:
    # Component rules, design-system.md: what has no row does not ship.
    named = " ".join(row.where for row in components_demo.inventory("Component inventory"))
    missing = sorted(
        path.stem
        for path in COMPONENT_TEMPLATES.glob("*.html")
        if not re.search(rf"components/{path.stem}(?![\w])", named)
    )
    assert not missing, "component template without an inventory row: " + ", ".join(missing)


def test_every_layout_primitive_has_an_inventory_row() -> None:
    # A class that starts a compositions-layer rule is a layout primitive unless it is a component.
    starts = {
        match.group(0)
        for name in STYLESHEETS
        for stack, selector_list, *_ in _parse((STATIC / name).read_text())[2]
        if "@layer compositions" in stack
        for complex_selector in _split_top(selector_list, ",")
        if (match := re.match(r"\.[-\w]+", _compounds(complex_selector)[0]))
    }
    rowed = {row.root for row in components_demo.inventory("Layout primitives")}
    missing = sorted(starts - rowed - set(_component_roots()))
    assert not missing, "layout primitive without an inventory row: " + ", ".join(missing)


_MARK = re.compile(r"approved \(\d{4}-\d{2}-\d{2}\)|proposed")


def _status_problems(
    document: Path = components_demo.DESIGN_SYSTEM, contracts: Path = components_demo.CONTRACTS
) -> list[str]:
    """What breaks the Status rule (component rule 3): a cell is the row's own mark or the link
    to its contract; a linked contract exists with the id of its file and one of the three
    statuses; every contract file is linked by exactly one row."""
    rows = (
        *(
            ("components", r.name, r.status)
            for r in components_demo.inventory("Component inventory", document)
        ),
        *(("components", r.name, r.status) for r in components_demo.families(document)),
        *(
            ("layouts", r.name, r.status)
            for r in components_demo.inventory("Layout primitives", document)
        ),
    )
    problems: list[str] = []
    linked: Counter[tuple[str, str]] = Counter()
    for directory, name, cell in rows:
        link = components_demo.contract_link(cell)
        if link is None:
            if not _MARK.fullmatch(cell):
                problems.append(f"{name}: Status is neither a mark nor a contract link")
            continue
        linked[link] += 1
        kind, stem = link
        path = contracts / kind / f"{stem}.md"
        if kind != directory:
            problems.append(
                f"{name}: links into {kind}/, its table's contracts are in {directory}/"
            )
        elif not path.is_file():
            problems.append(f"{name}: contract {kind}/{stem}.md does not exist")
        else:
            try:
                contract = components_demo.parse_contract(path.read_text())
            except ValueError as error:
                problems.append(f"{name}: contract {kind}/{stem}.md: {error}")
            else:
                if contract.id != stem:
                    problems.append(f"{name}: contract {kind}/{stem}.md has id {contract.id!r}")
    on_disk = {
        (directory, path.stem)
        for directory in ("components", "layouts")
        for path in (contracts / directory).glob("*.md")
    }
    problems += [
        f"contract {kind}/{stem}.md is linked by {linked[kind, stem]} rows, not one"
        for kind, stem in sorted(on_disk)
        if linked[kind, stem] != 1
    ]
    return problems


def test_every_inventory_row_has_a_status_or_its_contract() -> None:
    assert not _status_problems()


_BUTTON = f"{COMPONENT}/button"


def _problems(tmp_path: Path, **kwargs: Any) -> list[str]:
    return _status_problems(*project(tmp_path, **kwargs))


@pytest.mark.parametrize("status", ["hidden", "discoverable", "deprecated"])
def test_well_formed_links_in_every_table_pass(tmp_path: Path, status: str) -> None:
    problems = _problems(
        tmp_path,
        components=(link(COMPONENT, "button"), "proposed"),
        families=(link(COMPONENT, "group"),),
        layouts=(link(LAYOUT, "frame"), "approved (2026-10-11)"),
        contracts={
            _BUTTON: contract(status=status),
            f"{COMPONENT}/group": contract("group", status),
            f"{LAYOUT}/frame": contract("frame", status),
        },
    )
    assert not problems


def test_a_linked_row_shows_its_contracts_status_in_the_library(tmp_path: Path) -> None:
    document, root = project(
        tmp_path,
        components=(link(COMPONENT, "button"),),
        families=(link(COMPONENT, "group"),),
        contracts={_BUTTON: contract(), f"{COMPONENT}/group": contract("group", "hidden")},
    )
    assert components_demo.library_status(document, root) == {
        "button_0": "contract: discoverable \N{MIDDLE DOT} Group 0: contract: hidden"
    }


def test_a_row_with_a_mark_shows_the_mark_in_the_library(tmp_path: Path) -> None:
    document, root = project(tmp_path)
    assert components_demo.library_status(document, root) == {
        "button_0": "proposed \N{MIDDLE DOT} Group 0: proposed"
    }


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        pytest.param({"components": ("done",)}, "neither a mark nor", id="foreign-cell"),
        pytest.param(
            {"components": (link(COMPONENT, "button") + " approved",)},
            "neither a mark nor",
            id="link-with-extra-text",
        ),
        pytest.param(
            {"components": (link(COMPONENT, "button"),)}, "does not exist", id="missing-file"
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: "no frontmatter\n"},
            },
            "no frontmatter",
            id="no-frontmatter",
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: "---\nid: [unclosed\n---\n"},
            },
            "does not parse",
            id="unparsable-frontmatter",
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: "---\nstatus: hidden\n---\n"},
            },
            "has no id",
            id="missing-id",
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: contract("knob")},
            },
            "has id 'knob'",
            id="id-differs-from-stem",
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: contract(status="approved")},
            },
            "is not one of",
            id="foreign-status",
        ),
        pytest.param(
            {
                "layouts": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: contract()},
            },
            "its table's contracts are in layouts/",
            id="wrong-directory-for-the-table",
        ),
        pytest.param(
            {"contracts": {_BUTTON: contract()}},
            "linked by 0 rows",
            id="unlinked-contract",
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"), link(COMPONENT, "button")),
                "contracts": {_BUTTON: contract()},
            },
            "linked by 2 rows",
            id="contract-linked-twice",
        ),
        pytest.param(
            {
                "components": (link(COMPONENT, "button"),),
                "families": (link(COMPONENT, "button"),),
                "contracts": {_BUTTON: contract()},
            },
            "linked by 2 rows",
            id="contract-linked-across-tables",
        ),
        pytest.param(
            {"contracts": {f"{LAYOUT}/frame": contract("frame")}},
            "layouts/frame.md is linked by 0",
            id="unlinked-layout-contract",
        ),
    ],
)
def test_a_status_rule_breach_is_reported(
    tmp_path: Path, kwargs: dict[str, Any], reason: str
) -> None:
    problems = _problems(tmp_path, **kwargs)
    assert len(problems) == 1
    assert reason in problems[0]


def test_every_bulk_widget_has_its_chooser_selector() -> None:
    # without its selector a widget stays hidden whenever a field that uses it is chosen
    shown = {
        selector
        for rule in _parse((STATIC / "layouts.css").read_text())[2]
        if "--field-display" in rule.properties
        for selector in _split_top(rule.selectors, ",")
    }
    missing = {
        widget
        for widget in {f.value_input for f in bulk.FIELDS}
        if f'.chooser:has([name="field"] option:checked[data-widget="{widget}"]) '
        f'[data-bulk-value="{widget}"]' not in shown
    }
    assert not missing, f"layouts.css shows no chooser widget for {sorted(missing)}"
