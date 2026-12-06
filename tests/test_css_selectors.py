"""``scripts/css_selectors.py``: what a selector scores, the rules a stylesheet parses into, and the
class names a selector and the markup name."""

import pytest
from scripts import css_selectors


@pytest.mark.parametrize(
    ("selector", "points"),
    [
        (".ledger", 1),
        (".ledger td.fact > a", 3),
        ("tbody tr + tr", 4),
        ('[data-span="all"]', 2),
        (":where(.stack)", 2),
        (".pane:has(> .x .y)", 4),
        (".a:not(:has(option[value~='a b']:checked)) > .b", 6),
        (".x:nth-child(2n+1)::view-transition-old(root)", 1),
    ],
)
def test_a_selector_scores_its_compounds_and_its_tests(selector: str, points: int) -> None:
    assert css_selectors.score(selector) == points


def test_a_nested_rule_resolves_and_a_wrapped_value_is_one_declaration() -> None:
    css = """/* a { b } */
@layer components {
  .media-rows > div,
  .tiles {
    --x: var(
      --y,
      1rem
    );
    & figure { flex: 1; @starting-style { opacity: 0; } }
    > .z { content: "{;}" }
  }
}
"""
    rules = css_selectors.parse(css)
    assert [(rule.selectors, rule.line) for rule in rules] == [
        ((".media-rows > div", ".tiles"), 3),
        ((".media-rows > div figure", ".tiles figure"), 9),
        ((".media-rows > div > .z", ".tiles > .z"), 10),
    ]
    assert rules[0].declarations == (("--x", "var( --y, 1rem )"),)
    assert rules[1].declarations == (("flex", "1"), ("opacity", "0"))
    assert rules[2].declarations == (("content", '"{;}"'),)


def test_a_class_is_named_by_a_selector_and_used_by_markup() -> None:
    assert css_selectors.classes('.ledger td.fact:not([href$=".pdf"]) > .c-sig') == {
        "ledger",
        "fact",
        "c-sig",
    }
    markup = """<p class="pager {% if x %}is-set{% endif %}">
      el.className = 'menu'; el.classList.toggle("is-set");"""
    uses = css_selectors.class_uses(markup)
    assert (uses["pager"], uses["is-set"], uses["menu"], uses["ledger"]) == (1, 2, 1, 0)
