"""The state gallery: every inventory screen plus the interaction states declared here, shot per mode
and width to ``var/gallery/<state>.<mode>.<width>.png`` (``BUNDESARCHIV_GALLERY_DIR`` overrides),
each one's computed-style fingerprint beside it as ``<state>.<mode>.<width>.styles.json``
(``_styles.py``).
"""

import io
import json
import os
import re
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from django.template.loader import render_to_string
from playwright.sync_api import Browser, FilePayload, Locator, Page, Route, expect
from tests.e2e._corpus import KARTEN_ULID, TEMPLATE_ULID, CorpusHandles, _png
from tests.e2e._pages import (
    LIST,
    READING_QUERY,
    SCREENS,
    Screen,
    reach_at,
    reach_search_suggestions,
    reach_tag_suggestions,
)
from tests.e2e._styles import fingerprint, force_interaction
from tests.e2e.conftest import add_archivist_cookies

from bundesarchiv.app.web.suggestions import Entry, Group

#: Shot under the emulated ``prefers-color-scheme``, with no theme cookie.
MODES: tuple[Literal["light", "dark"], ...] = ("light", "dark")

#: 1440 shows the pane beside the ledger; 680 is below the 80rem switch, where the pane collapses.
WIDTHS: tuple[int, ...] = (1440, 680)

#: A phone, for the states a mockup was drawn at 390 for.
PHONE: tuple[int, ...] = (390,)

#: The narrowest phone the design holds.
PHONE_NARROW = 375

PHONE_LANDSCAPE = 667


@dataclass(frozen=True, slots=True)
class GalleryState:
    name: str
    what: str
    archivist: bool
    reach: Callable[[Page, str, CorpusHandles], None]
    full_page: bool = (
        True  # False for a full-viewport overlay: the shot is the viewport, not the page
    )
    widths: tuple[int, ...] = WIDTHS
    height: int = 900


def real_audio(page: Page, players: int, audios: str = "main audio-player audio") -> None:
    """The first ``players`` of the ``audios`` elements get a playable recording, 30 seconds of
    silence: the corpus's MP3s are dummy bytes no browser plays."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as recording:
        recording.setnchannels(1)
        recording.setsampwidth(1)
        recording.setframerate(8000)
        recording.writeframes(b"\x80" * 8000 * 30)
    body = buffer.getvalue()

    def answer(route: Route) -> None:
        # a byte range, as nginx answers one: without it the browser cannot seek
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", route.request.headers.get("range", ""))
        if asked is None:
            route.fulfill(body=body, content_type="audio/wav")
            return
        start, end = int(asked[1]), int(asked[2] or len(body) - 1)
        route.fulfill(
            status=206,
            body=body[start : end + 1],
            headers={
                "Content-Type": "audio/wav",
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{len(body)}",
            },
        )

    sources = page.locator(audios).evaluate_all("all => all.map(a => a.src)")
    for src in sources[:players]:
        page.route(src, answer)


def _paused_at_12_and_failed(page: Page, playable: Locator, unplayable: Locator) -> None:
    """``playable`` started, paused and moved to 0:12; ``unplayable`` started into its error;
    nothing focused."""
    playable.locator("[data-play]").click()
    expect(playable).to_have_attribute("data-state", "playing")
    playable.locator("[data-play]").click()
    expect(playable).to_have_attribute("data-state", "paused")
    playable.locator("audio").evaluate(
        "audio => new Promise(seeked => {"
        " audio.addEventListener('seeked', seeked, { once: true }); audio.currentTime = 12; })"
    )
    expect(playable.locator("[data-time]")).to_have_text("0:12 / 0:30")
    expect(playable).to_have_attribute("data-state", "paused")
    unplayable.locator("[data-play]").click()
    expect(unplayable).to_have_attribute("data-state", "error")
    page.evaluate("document.activeElement.blur()")


def long_suggestions(route: Route) -> None:
    """The suggestions route's answer for "lager", through the real template: long titles, every
    kind of group and big counts, which the corpus is too small to offer."""
    groups = (
        Group(
            "Einträge",
            tuple(
                Entry(
                    "",
                    "Lager",
                    f"chronik der Ferienlager in der Rhön und im Harz {n}",
                    "/x",
                    date=date,
                )
                for n, date in enumerate(("2012", "2012-07-14", "1963"))
            ),
        ),
        Group(
            "Autor",
            tuple(Entry("", "Lager", f"leitung Ost {n}", "/x", count="2.012") for n in (1, 2)),
        ),
        Group("Ort", tuple(Entry("", "Lager", f"platz {n}", "/x", count="12") for n in (1, 2))),
        Group("Schlagworte", (Entry("", "Lager", "feuer", "/x", count="1.012"),)),
    )
    body = render_to_string(
        "workbench/_suggestions.html",
        {
            "groups": groups,
            "text": "lager",
            "total": 2012,
            "total_label": "2.012",
            "all_href": "/y",
            "all_option": "/suggestions/list" not in route.request.url,
        },
    )
    route.fulfill(status=200, content_type="text/html", body=body)


def _reach_suggestions_marked(path: str) -> Callable[[Page, str, CorpusHandles], None]:
    """``path`` with "lager" typed in its search field, answered by ``long_suggestions``, the
    first option marked."""

    def reach(page: Page, base: str, _corpus: CorpusHandles) -> None:
        page.route(re.compile(r"/suggestions(/list)?\?"), long_suggestions)
        page.goto(base + path)
        # a slow run may also ask for "la": the list on show is the answer for the whole word
        with page.expect_response(re.compile(r"/suggestions(/list)?\?(.*&)?q=lager(&|$)")):
            page.locator("#search-field").press_sequentially("lager")
        expect(page.locator(".autocomplete-list")).to_be_visible()
        results = page.locator("#results")
        if results.count():
            # the list answers the typing too; htmx pushes the URL before its swap and drops the
            # request class only after it
            expect(page).to_have_url(re.compile(r"[?&]q=lager(&|$)"))
            expect(results).not_to_have_class(re.compile(r"\bhtmx-request\b"))
        page.keyboard.press("ArrowDown")
        expect(page.locator(".autocomplete-list [role='option']").first).to_have_attribute(
            "aria-selected", "true"
        )

    return reach


def _reach_pagers(page: Page, base: str, _corpus: CorpusHandles) -> None:
    """The component library's pager samples at the top of the viewport: the corpus has no
    two-page list."""
    page.goto(base + "/_dev/components/")
    page.locator("h2", has_text="Pagination").evaluate("h => h.scrollIntoView()")


def _reach_audio_player_demo(page: Page, base: str, _corpus: CorpusHandles) -> None:
    """The library's audio player samples: per mode the first started and paused at 0:12, the
    second unplayable."""
    page.goto(base + "/_dev/components/")
    real_audio(page, 2, audios="audio-player audio[src$='.wav']")
    players = page.locator("audio-player")
    for started, unplayable in ((0, 1), (2, 3)):
        _paused_at_12_and_failed(page, players.nth(started), players.nth(unplayable))
    page.locator("#demo-audio-player").evaluate("h => h.scrollIntoView()")


def _screen_state(screen: Screen) -> GalleryState:
    """One inventory screen as a gallery state — the screen already carries HOW to reach it."""
    return GalleryState(screen.name, screen.what, screen.archivist, screen.reach)


def _reach_slot_open(
    path: str, *, last: bool = False
) -> Callable[[Page, str, CorpusHandles], None]:
    """``path`` with its search sentence's first slot open, or its ``last``."""

    def reach(page: Page, base: str, _corpus: CorpusHandles) -> None:
        page.goto(base + path)
        slots = page.locator(".search-sentence-slots .menu-button")
        (slots.last if last else slots.first).click()

    return reach


def _reach_sound(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.sound_ulid}")


def _reach_published(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.published_ulid}")


def _reach_songs(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.songs_ulid}")


def _reach_songs_started(page: Page, base: str, corpus: CorpusHandles) -> None:
    _reach_songs(page, base, corpus)
    real_audio(page, 1)
    first, third = (page.locator("main audio-player").nth(n) for n in (0, 2))
    _paused_at_12_and_failed(page, first, third)


def _reach_plus_filter_open(page: Page, base: str, _corpus: CorpusHandles) -> None:
    # on S the trigger is "Filter"; click whichever is visible
    page.goto(f"{base}/articles")
    triggers = page.locator(":is(.search-sentence-add, .search-sentence-more) .menu-button")
    triggers.filter(visible=True).click()


def _reach_new_article_open(page: Page, base: str, _corpus: CorpusHandles) -> None:
    page.goto(f"{base}{LIST}")
    page.click(".band [popovertarget]")


def _reach_columns_open(page: Page, base: str, _corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles")
    page.get_by_role("button", name="Spalten …").click()


def _reach_bulk(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}{LIST}?selection={corpus.published_ulid}&selection={corpus.second_ulid}")
    page.click('[popovertarget="field-change"]')


def _rendered(template: str) -> Callable[[Page, str, CorpusHandles], None]:
    """A page Django renders outside any view, from a template that reads nothing from the
    request; no route fails on purpose. Shown on the app's origin so its stylesheets load."""

    def reach(page: Page, base: str, _corpus: CorpusHandles) -> None:
        page.goto(f"{base}/articles")
        page.set_content(render_to_string(template))

    return reach


def _reach_not_found(page: Page, base: str, _corpus: CorpusHandles) -> None:
    page.goto(f"{base}/gibt-es-nicht")


def _reach_edit_more_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.draft_ulid}/edit")
    page.click(".record-meta .menu-button")


def _reach_edit_remove_confirm(page: Page, base: str, corpus: CorpusHandles) -> None:
    """The no-JS remove's first step: its form submitted natively, past htmx's confirm."""
    page.goto(f"{base}/articles/{corpus.published_ulid}/edit")
    page.locator("form[id^='remove-prompt-']").first.evaluate("form => form.submit()")
    page.locator(".file-row-tools.confirm").wait_for()


def _reach_edit_delete_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    _reach_edit_more_open(page, base, corpus)
    page.click('[popovertarget="delete"]')


def _reach_edit_uploading(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.published_ulid}/edit")
    patches: list[Route] = []

    def hold_the_second_piece(route: Route) -> None:
        if route.request.method == "PATCH":
            patches.append(route)
            if len(patches) == 2:
                return  # never answered: the first file's first piece is in, its second under way
        route.continue_()

    page.route("**/media/uploads/*", hold_the_second_piece)
    scan = FilePayload(name="scan.tif", mimeType="image/tiff", buffer=bytes(9 * 1024 * 1024))
    pictures = [
        FilePayload(name=f"foto-{n}.png", mimeType="image/png", buffer=_png((n, 20, 30)))
        for n in (1, 2)
    ]
    page.set_input_files('#media-drawer input[type="file"]', [scan, *pictures])
    progress = page.locator("#upload-progress")
    expect(progress).not_to_contain_text("· 0 %")
    progress.scroll_into_view_if_needed()


def _reach_edit_upload_failed(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.published_ulid}/edit")
    refusals = [413, 404]
    page.route("**/media/uploads", lambda route: route.fulfill(status=refusals.pop(0), body=""))
    page.set_input_files(
        '#media-drawer input[type="file"]',
        [
            FilePayload(name="scan.pdf", mimeType="application/pdf", buffer=b"%PDF-1.4"),
            FilePayload(name="foto.jpg", mimeType="image/jpeg", buffer=b"\xff\xd8"),
        ],
    )
    notice = page.locator("#upload-notice")
    expect(notice).to_contain_text("foto.jpg")
    expect(page.locator("#upload-progress")).to_be_hidden()
    notice.scroll_into_view_if_needed()


def _reach_detail_actions_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.published_ulid}")
    page.click(".split-button .menu-button")


def _reach_detail_versions_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.published_ulid}")
    page.click('[popovertarget="versions"]')


def _reach_detail_delete_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.published_ulid}")
    page.click(".split-button .menu-button")
    page.click('[popovertarget="delete"]')


def _reach_detail_publish_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.draft_ulid}")
    page.click('button:has-text("Veröffentlichen")')


def _reach_detail_template_actions_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.template_ulid}")
    page.click(".split-button .menu-button")


def _reach_edit_template_refused(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.draft_ulid}/edit")
    page.check('main input[name="template"]')
    page.select_option('main select[name="lifecycle"]', "published")
    page.click('main button:has-text("Speichern")')
    page.locator("#field-template-error").wait_for()


def _reach_detail_in_trash_confirm_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.marked_ulid}")
    page.click('[popovertarget="delete-permanently"]')


def _reach_detail_lightbox_open(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.many_ulid}")
    page.locator(".media-rows a").nth(2).click()
    page.locator(".lightbox-strip").wait_for(state="visible")
    # the shown picture is the fourth: cover, then the third row tile
    page.wait_for_function(
        "() => document.querySelectorAll('.lightbox-strip img')[3].naturalWidth > 0"
    )
    page.evaluate("() => Promise.all(document.getAnimations().map((a) => a.finished))")


def _reach_trash_emptied(page: Page, base: str, _corpus: CorpusHandles) -> None:
    # Each width reaches this again on the same corpus, so only the first reach deletes.
    page.goto(f"{base}/trash")
    delete = page.locator("main a", has_text="Endgültig löschen …")
    if delete.count():
        delete.click()
        page.locator("main form button[type=submit]").click()
        page.wait_for_url("**/trash")


def _reach_edit_date_help(page: Page, base: str, corpus: CorpusHandles) -> None:
    page.goto(f"{base}/articles/{corpus.draft_ulid}/edit")
    page.click("#field-date-hint .help")


def _reach_edit_rejected(page: Page, base: str, corpus: CorpusHandles) -> None:
    # Gruppe(n) with no Gruppen; also the C13 error-border shot.
    page.goto(f"{base}/articles/{corpus.published_ulid}/edit")
    page.select_option('main select[name="audience"]', "groups")
    page.click('main button:has-text("Speichern")')
    page.wait_for_selector(".record-meta .error")


def _reach_edit_more_details(page: Page, base: str, corpus: CorpusHandles) -> None:
    # the published record holds no custom row
    page.goto(f"{base}/articles/{corpus.published_ulid}/edit")
    page.click('button:has-text("+ Angabe hinzufügen")')
    page.fill('#custom-bag input[name="custom_key"]', "Legacy-ID")
    page.fill('#custom-bag input[name="custom_value"]', "1293")


def _reach_edit_conflict(page: Page, base: str, corpus: CorpusHandles) -> None:
    # "Inzwischen geändert": a second tab saves a change and takes it back (new versions, the same
    # content, so the notice shows only this tab's edits), then this tab's edits lose the CAS race
    page.goto(f"{base}/articles/{corpus.published_ulid}/edit")
    other = page.context.new_page()
    try:
        other.goto(page.url)
        creator = other.input_value('input[name="creator"]')
        for value in (f"{creator} (zuvor)", creator):
            other.goto(page.url)
            other.fill('input[name="creator"]', value)
            other.click('main button:has-text("Speichern")')
            other.wait_for_url(lambda url: "/edit" not in url)
    finally:
        other.close()
    page.fill('input[name="date"]', "1962~")
    page.fill('textarea[name="body"]', "Fahrtenbericht mit Liedern.")
    page.click('main button:has-text("Speichern")')
    page.wait_for_selector(".conflict-notice")
    # the fills scrolled the page, and the sticky margin would be shot mid-page
    page.evaluate("window.scrollTo(0, 0)")


def _reach_bulk_confirm_error(page: Page, base: str, corpus: CorpusHandles) -> None:
    _reach_bulk(page, base, corpus)
    page.select_option('select[name="field"]', "media_type")
    page.select_option('select[name="value_media_type"]', "")
    page.click('button:has-text("Änderung prüfen")')
    page.wait_for_selector(".column .error")


#: Second states of an inventory screen: a menu opened, a save rejected. A whole screen belongs in
#: _pages.SCREENS.
_INTERACTION_STATES: tuple[GalleryState, ...] = (
    GalleryState(
        "workbench-slot-open",
        "workbench, the search sentence's Sammlungsteil slot open",
        True,
        _reach_slot_open("/articles"),
    ),
    GalleryState(
        "workbench-type-slot-open",
        "workbench under Schrifttum, the Dokumenttyp slot open: it clears to any Medienart or any"
        " Dokumenttyp",
        True,
        _reach_slot_open("/articles?media_type=Schrifttum&document_type=Protokoll", last=True),
    ),
    GalleryState(
        "workbench-filter-open",
        "workbench, the search sentence's '+ Filter' open (on S: 'Filter')",
        True,
        _reach_plus_filter_open,
    ),
    GalleryState(
        "workbench-filter-fold-open",
        "workbench on a phone, the folded 'Filter' open: between the gutters, a head over each"
        " list, scrolling inside the viewport (an iPhone SE's height, so the corpus's lists overflow)",
        True,
        _reach_plus_filter_open,
        full_page=False,
        widths=PHONE,
        height=667,
    ),
    GalleryState(
        "workbench-columns-open",
        "workbench, the 'Spalten …' check list open at the tool row's end edge",
        True,
        _reach_columns_open,
    ),
    GalleryState(
        "workbench-selecting",
        "workbench in selection mode, nothing ticked: 'Abbrechen', 'Feld ändern …' and the"
        " checkbox column with its select-all head",
        True,
        reach_at(f"{LIST}?selection="),
    ),
    GalleryState(
        "workbench-bulk", "workbench, selection + 'Feld ändern …' open", True, _reach_bulk
    ),
    GalleryState(
        "workbench-reading-phone",
        "workbench, the Lesesaal on a phone (the mockup's 390)",
        True,
        reach_at(f"{LIST}?q={READING_QUERY}"),
        widths=PHONE,
    ),
    GalleryState(
        "detail-sound-phone",
        "the article page of a film and a recording on a phone: no cover, a list of two files",
        True,
        _reach_sound,
        widths=PHONE,
    ),
    GalleryState(
        "header-landscape-phone",
        "a phone turned sideways: the header in two rows",
        True,
        _reach_published,
        full_page=False,
        widths=(PHONE_LANDSCAPE,),
        height=375,
    ),
    GalleryState(
        "detail-songs-phone",
        "the article page of five recordings with long names and captions on a phone: a list,"
        " each title beside its glyph",
        True,
        _reach_songs,
        widths=PHONE,
    ),
    GalleryState(
        "detail-songs-started",
        "the article page of five recordings: the first paused at 0:12 with its timeline, the"
        " third unplayable, the rest idle",
        True,
        _reach_songs_started,
        widths=(1440, *PHONE, 320),
    ),
    GalleryState(
        "library-audio-player",
        "the component library's audio player standing alone: one paused at 0:12 with its"
        " timeline, one unplayable",
        True,
        _reach_audio_player_demo,
        full_page=False,
        widths=(1440, *PHONE),
    ),
    GalleryState(
        "workbench-reading-sorted",
        "workbench, the Lesesaal sorted by date from the table: the sentence names the sort",
        True,
        reach_at(f"{LIST}?q={READING_QUERY}&sort=-date"),
    ),
    GalleryState(
        "workbench-table-query",
        "workbench, the table with a query: 'Auswählen' sits apart from the view switch",
        True,
        reach_at(f"{LIST}?q={READING_QUERY}&view=table"),
        widths=(*WIDTHS, *PHONE),
    ),
    GalleryState(
        "workbench-sentence-wrap",
        "workbench, a search sentence with filters set, wrapping: no line starts with the dot",
        True,
        reach_at(f"{LIST}?q=Lager&tag=sommer&media_type=Foto(s)"),
        widths=(*WIDTHS, *PHONE),
    ),
    GalleryState(
        "pagers",
        "the pager samples: page 2 and page 1 of many, stepped; one page; each led by Pro Seite",
        False,
        _reach_pagers,
        full_page=False,
        widths=(1440, *PHONE),
    ),
    GalleryState(
        "workbench-templates",
        "workbench filtered to the Vorlagen: the removable chip, no Vorlage mark on the rows",
        True,
        reach_at(f"{LIST}?templates=1"),
    ),
    GalleryState(
        "workbench-empty-collection",
        "workbench filtered to a Sammlungsteil holding no record: its empty state with"
        " '+ Neuer Eintrag'",
        True,
        reach_at(f"{LIST}?collection={KARTEN_ULID}"),
    ),
    GalleryState(
        "bulk-confirm-error",
        "bulk edit, confirm surface rejected: the chooser re-rendered under the message",
        True,
        _reach_bulk_confirm_error,
    ),
    GalleryState(
        "edit-more-open",
        "the edit surface, the margin's 'Mehr …' menu open (a draft)",
        True,
        _reach_edit_more_open,
    ),
    GalleryState(
        "edit-uploading",
        "the edit surface with media, three files chosen: the first one's second piece under way",
        True,
        _reach_edit_uploading,
    ),
    GalleryState(
        "edit-upload-failed",
        "the edit surface after two chosen files failed: one too large, one aborted, each named",
        True,
        _reach_edit_upload_failed,
    ),
    GalleryState(
        "edit-remove-confirm",
        "the edit surface, the no-JS remove asking 'Wirklich entfernen? Ja Nein' in a media row",
        True,
        _reach_edit_remove_confirm,
    ),
    GalleryState(
        "edit-delete-open",
        "the edit surface, a draft's Löschen confirm open from 'Mehr …' (the margin's own panel)",
        True,
        _reach_edit_delete_open,
    ),
    GalleryState(
        "new-article-open",
        "the header's 'Neuer Eintrag' panel open from '+ Neu …' (Titel and Sammlungsteil)",
        True,
        _reach_new_article_open,
    ),
    GalleryState(
        "new-article-open-phone",
        "the header's 'Neuer Eintrag' panel open on a phone: between the page gutters",
        True,
        _reach_new_article_open,
        widths=PHONE,
    ),
    GalleryState(
        "detail-actions-open",
        "the article page, the split button's menu open (Duplizieren, Löschen)",
        True,
        _reach_detail_actions_open,
    ),
    GalleryState(
        "detail-versions-open",
        "the article page of a record edited twice, its version list open (who edited when)",
        True,
        _reach_detail_versions_open,
    ),
    GalleryState(
        "detail-lightbox-open",
        "the article page of seven photos, the lightbox open on the third row tile",
        False,
        _reach_detail_lightbox_open,
        full_page=False,
    ),
    GalleryState(
        "detail-delete-open",
        "the article page, the delete confirm open from the menu (what goes, the one red button)",
        True,
        _reach_detail_delete_open,
    ),
    GalleryState(
        "detail-publish-open",
        "the article page, a draft's Veröffentlichen confirmation open (who will see it)",
        True,
        _reach_detail_publish_open,
    ),
    GalleryState(
        "detail-template-actions-open",
        "the article page of a Vorlage, the menu open: 'Neuer Entwurf aus Vorlage', no"
        " Veröffentlichen",
        True,
        _reach_detail_template_actions_open,
    ),
    GalleryState(
        "detail-in-trash-confirm-open",
        "the article page of a record in the Papierkorb, its Endgültig löschen confirm open (red)",
        True,
        _reach_detail_in_trash_confirm_open,
    ),
    GalleryState(
        "trash-emptied",
        "the Papierkorb after Endgültig löschen: where it lands, now empty",
        True,
        _reach_trash_emptied,
    ),
    GalleryState(
        "edit-date-help",
        "the edit surface, the Datierung hint's ⓘ popover open (the notation list)",
        True,
        _reach_edit_date_help,
    ),
    GalleryState(
        "edit-tag-suggestions",
        "the edit surface, the Schlagworte field suggesting for the line being typed",
        True,
        reach_tag_suggestions,
    ),
    GalleryState(
        "start-suggestions",
        "the start page, the search field suggesting Einträge and Autor for what is typed",
        True,
        reach_search_suggestions,
    ),
    GalleryState(
        "list-suggestions-marked",
        'the list page, the search field suggesting for "lager" with the first option marked',
        True,
        _reach_suggestions_marked(LIST),
        widths=(1440, PHONE_NARROW),
    ),
    GalleryState(
        "start-suggestions-marked",
        'the start page, "lager" suggested on a phone with the first option marked',
        True,
        _reach_suggestions_marked("/"),
        widths=(PHONE_NARROW,),
    ),
    GalleryState(
        "edit-rejected",
        "the edit surface rejected: a Gruppen error in the margin",
        True,
        _reach_edit_rejected,
    ),
    GalleryState(
        "edit-template",
        "the edit surface of a Vorlage: the box ticked, the Status without Veröffentlicht",
        True,
        reach_at(f"/articles/{TEMPLATE_ULID}/edit"),
    ),
    GalleryState(
        "edit-template-refused",
        "the edit surface rejected: Vorlage ticked with Veröffentlicht, the error in the margin",
        True,
        _reach_edit_template_refused,
    ),
    GalleryState(
        "edit-conflict",
        "the edit surface after a lost CAS race: the notice in the margin, each changed field marked",
        True,
        _reach_edit_conflict,
    ),
    GalleryState(
        "edit-more-details",
        "the edit surface, one Weitere Angaben row added and filled (unsaved)",
        True,
        _reach_edit_more_details,
    ),
    GalleryState(
        "csrf-refused",
        "a form posted with a stale token: the 'form expired' page (403)",
        True,
        _rendered("403_csrf.html"),
    ),
    GalleryState("server-error", "the server error page (500)", True, _rendered("500.html")),
    GalleryState(
        "not-found", "the 404 page, shared by every deny and unmatched path", True, _reach_not_found
    ),
)

#: Stable order: the gallery is a design contract.
STATES: tuple[GalleryState, ...] = (
    *(_screen_state(screen) for screen in SCREENS),
    *_INTERACTION_STATES,
)


def gallery_dir() -> Path:
    """Where the PNGs land: ``var/gallery/`` at the repo root by default, overridable by env."""
    default = Path(__file__).resolve().parent.parent.parent / "var" / "gallery"
    return Path(os.environ.get("BUNDESARCHIV_GALLERY_DIR") or default)


def render_state(
    browser: Browser,
    base_url: str,
    corpus: CorpusHandles,
    state: GalleryState,
    out_dir: Path | None = None,
) -> list[Path]:
    out = out_dir if out_dir is not None else gallery_dir()
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for width in state.widths:
        context = browser.new_context(
            color_scheme=MODES[0], viewport={"width": width, "height": state.height}
        )
        try:
            if state.archivist:
                add_archivist_cookies(context, base_url)
            page = context.new_page()
            state.reach(page, base_url, corpus)
            rest: dict[str, list[str]] = {}
            for mode in MODES:
                page.emulate_media(color_scheme=mode)
                target = out / f"{state.name}.{mode}.{width}.png"
                page.screenshot(path=str(target), full_page=state.full_page)
                written.append(target)
                rest[mode] = fingerprint(page)
            # after the shots: forcing hover and focus must never reach a PNG
            force_interaction(context, page)
            for mode in MODES:
                page.emulate_media(color_scheme=mode)
                target = out / f"{state.name}.{mode}.{width}.styles.json"
                target.write_text(json.dumps({"rest": rest[mode], "forced": fingerprint(page)}))
                written.append(target)
        finally:
            context.close()
    return written
