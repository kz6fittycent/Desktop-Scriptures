"""Standalone test script for the Word Study tab (ui/word_study_panel.py)
and the lexicon entry view it shares with LexiconDialog
(ui/lexicon_dialog.py). No test framework (see tests/test_ask.py's own
docstring for why); offscreen Qt, the shipped data/scriptures.db's real
lexicon, read-only.

Run directly:

    python3 tests/test_word_study.py
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from scriptures import data_access as da  # noqa: E402
from scriptures.db import connect  # noqa: E402
from scriptures.ui import theme  # noqa: E402
from scriptures.ui.lexicon_dialog import LexiconDialog, LexiconEntryView  # noqa: E402
from scriptures.ui.word_study_panel import INTRO, WordStudyPanel  # noqa: E402


def _conn(tmp: Path):
    # A copy, since connect() writes schema/settings into what it opens.
    shutil.copy(PROJECT_ROOT / "data" / "scriptures.db", tmp / "s.db")
    return connect(tmp / "s.db")


def test_look_up_shows_matches_and_the_best_entry() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        panel = WordStudyPanel(_conn(tmp))
        panel.look_up("  anointed ")
        assert panel._input.text() == "anointed"
        assert panel._buttons[0].strongs == "H4899" and panel._buttons[0].isChecked()
        assert panel._entry.isVisibleTo(panel) and panel._entry._current == "H4899"
        # Picking another match shows it instead.
        other = panel._buttons[1]
        other.click()
        assert panel._entry._current == other.strongs and other.isChecked()
        assert not panel._buttons[0].isChecked()
        # A new lookup replaces the old matches.
        panel.look_up("Messiah")
        assert {b.strongs for b in panel._buttons} == {"H4899", "G3323"}  # Hebrew and Greek
        panel.look_up("qwertyuiop")
        assert not panel._buttons and "No Hebrew, Aramaic, or Greek word" in panel._status.text()
        panel.look_up("")
        assert panel._status.text() == INTRO
        # Reading the New Testament, Greek words are listed first.
        greek_panel = WordStudyPanel(panel._conn, "greek")
        greek_panel.look_up("love")
        assert greek_panel._buttons[0].strongs.startswith("G"), [b.strongs for b in greek_panel._buttons]
        print("test_look_up_shows_matches_and_the_best_entry: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_derivation_links_and_back() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)
        view = LexiconEntryView(conn)
        view.show_entry("H4899")
        assert not view._back.isVisibleTo(view)
        assert 'href="H4886"' in view._body.text()
        view._follow("H4886")
        assert view._current == "H4886" and view._back.isVisibleTo(view)
        view.go_back()
        assert view._current == "H4899" and not view._back.isVisibleTo(view)
        # A fresh lookup starts a new history.
        view._follow("H4886")
        view.show_entry("H7676")
        assert not view._back.isVisibleTo(view)
        dialog = LexiconDialog(conn, "H6005")
        assert dialog.windowTitle() == "Hebrew word - Strong's H6005"
        # Greek: left to right, and its Hebrew-origin links work.
        view.show_entry("G2584")
        assert view._word.layoutDirection() == Qt.LayoutDirection.LeftToRight
        assert 'href="H3723"' in view._body.text() and 'href="H5151"' in view._body.text()
        view._follow("H5151")
        assert view._current == "H5151" and view._word.layoutDirection() == Qt.LayoutDirection.RightToLeft
        print("test_derivation_links_and_back: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_book_of_mormon_name_card() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)
        # The data: each tier, group forms, and ordinary words aren't names.
        shazer = da.get_bom_name(conn, "shazer")
        assert shazer.tier == "hebrew_root" and shazer.strongs == ["H7806"] and len(shazer.proposals) == 3
        assert shazer.sources[0][1].startswith("https://onoma.lib.byu.edu/")
        assert da.get_bom_name(conn, "Irreantum").meaning == "many waters"
        assert da.get_bom_name(conn, "Deseret").tier == "defined"  # lowercase in Ether 2:3
        assert da.get_bom_name(conn, "Nephites").name == "Nephi"
        assert da.get_bom_name(conn, "Lehi").tier == "biblical"
        assert da.get_bom_name(conn, "Zarahemla").tier == "proposed"
        assert da.get_bom_name(conn, "faith") is None

        panel = WordStudyPanel(conn)
        panel.look_up("Shazer")
        card = panel._name_card
        assert card is not None and not panel._buttons  # no letter-alike lexicon matches
        text = " ".join(label.text() for label in card.findChildren(QLabel))
        assert "Hebrew root" in text and "Mormon 9:32-34" in text and 'href="H7806"' in text
        panel._show_strongs("H7806")
        assert panel._entry._current == "H7806" and panel._entry.isVisibleTo(panel)
        # Defined in the text itself: no "proposed" reminder.
        panel.look_up("Liahona")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Defined in the Book of Mormon" in text and "Mormon 9:32-34" not in text
        # A Jaredite name gets the Ether note instead of Mormon 9's.
        panel.look_up("Coriantumr")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Jaredite name" in text and "Ether 1:33-35" in text and "Mormon 9:32-34" not in text
        # Every name has been researched, and links its Onomasticon page.
        assert not conn.execute("SELECT 1 FROM bom_names WHERE tier = ''").fetchone()
        assert not conn.execute(
            "SELECT 1 FROM bom_names WHERE volume = 'book-of-mormon' AND sources NOT LIKE '%onoma.lib.byu.edu%'"
        ).fetchone()
        # Study notes (Sidom's burning, Alma 15:3) and related names, which open
        # each other's cards.
        panel.look_up("Sidom")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Alma 15:3" in text and 'href="H5467"' in text and 'href="name:Sidon"' in text
        assert "without vowels" in text
        panel._follow_card_link("name:Sidon")
        assert panel._input.text() == "Sidon" and panel._name_card is not None
        # Names that are also money words (Alma 11) are still names.
        assert da.get_bom_name(conn, "Shiblon").tier == "proposed"
        assert "Mulek" in da.get_bom_name(conn, "Melek").related[0][2]
        # A biblical name keeps its lexicon matches; an ordinary word gets no card.
        panel.look_up("Lehi")
        assert panel._name_card is not None and panel._buttons[0].strongs == "H3895"
        panel.look_up("anointed")
        assert panel._name_card is None and panel._buttons
        print("test_book_of_mormon_name_card: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_right_click_lookup_opens_the_tab() -> None:
    from scriptures.ui.reading_view import ReadingView

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)
        chapter_id = conn.execute(
            "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id "
            "WHERE b.name = 'Psalms' AND c.chapter_number = 2 AND b.volume_id = 1"
        ).fetchone()[0]
        view = ReadingView(conn, chapter_id, "Psalms 2", da.get_verses(conn, chapter_id),
                           theme.get_reading_palette("day"), "Serif", 14)
        assert view._side_tabs.currentIndex() == 0
        assert view._side_tabs.tabText(3) == "Word Study"
        view._on_word_lookup_requested("anointed")
        assert view._side_tabs.currentWidget() is view._word_study_panel
        assert view._word_study_panel._entry._current == "H4899"
        print("test_right_click_lookup_opens_the_tab: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_exact_word_in_a_verse() -> None:
    """Right-clicking a word in a tagged verse puts the word behind it
    there first: "anointed" in Psalm 2:2 is mashiach (H4899), and "loved"
    in John 3:16 agapao (G25) - in the KJV, and in the JST's same verse."""
    from scriptures.ui.reading_view import ReadingView

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)

        def chapter(volume: str, book: str, number: int) -> int:
            return conn.execute(
                "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id JOIN volumes v ON v.id = b.volume_id "
                "WHERE v.slug = ? AND b.name = ? AND c.chapter_number = ?", (volume, book, number)
            ).fetchone()[0]

        for volume, book, number, verse_number, word, strongs in (
            ("holy-bible", "Psalms", 2, 2, "anointed", "H4899"),
            ("holy-bible", "John", 3, 16, "loved", "G25"),
            ("inspired-version", "John", 3, 16, "loved", "G25"),
        ):
            chapter_id = chapter(volume, book, number)
            verses = da.get_verses(conn, chapter_id)
            view = ReadingView(conn, chapter_id, f"{book} {number}", verses,
                               theme.get_reading_palette("day"), "Serif", 14)
            verse = next(v for v in verses if v.verse_number == verse_number)
            view._on_word_lookup_requested(word, verse, verse.text.index(word))
            panel = view._word_study_panel
            assert panel._exact == [strongs], (volume, book, panel._exact)
            assert panel._entry._current == strongs
            assert panel._buttons[0].text().startswith("In this verse")
            assert f"In {book} {number}:{verse_number}" in panel._status.text()
        # A word the translators supplied has nothing behind it: the general matches.
        assert da.get_word_strongs(conn, "holy-bible", "Genesis 1:1", "In the beginning God", 3) == []
        print("test_exact_word_in_a_verse: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_book_of_mormon_words() -> None:
    """Words that aren't names - ziff, cureloms, the Alma 11 measures -
    get a "word" card, are links in the text, and "Leah" in the Bible
    stays Jacob's wife (the user's report, #65)."""
    from scriptures.ui.reading_view import _link_spans

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)
        ziff = da.get_bom_name(conn, "ziff")
        assert ziff.kind == "word" and ziff.tier == "proposed" and "metal" in ziff.meaning
        assert da.get_bom_name(conn, "Ziff").name == "ziff"  # typed with a capital
        assert da.get_bom_name(conn, "senums").name == "senum"
        assert da.get_bom_name(conn, "limnah").tier == "defined"
        assert da.get_bom_name(conn, "cureloms").people == "jaredite"
        # Names stay names, lowercase money uses included.
        assert da.get_bom_name(conn, "amnor").name == "Amnor"
        assert da.get_bom_name(conn, "shiblons").name == "Shiblon"
        # The measure is "leah"; "Leah" is the Bible's.
        assert da.get_bom_name(conn, "leah").name == "leah"
        assert da.get_bom_name(conn, "Leah") is None

        panel = WordStudyPanel(conn)
        panel.look_up("ziff")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Book of Mormon word" in text and "name" not in text.split("·")[0]
        assert "Mormon 9:32-34" in text and "onoma.lib.byu.edu/index.php/ZIFF" in text
        panel.look_up("cumoms")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Jaredite word" in text and "This is a Jaredite word" in text
        # A measure: its value is defined, its origin proposed - so the note shows.
        panel.look_up("senine")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Defined in the Book of Mormon" in text and "Mormon 9:32-34" in text
        panel.look_up("Leah")
        assert panel._name_card is None and panel._buttons[0].strongs == "H3812"

        chapter = conn.execute(
            "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id "
            "WHERE b.name = 'Alma' AND c.chapter_number = 11"
        ).fetchone()[0]
        verses = da.get_verses(conn, chapter)
        spans = _link_spans(conn, chapter, verses)
        verse6 = next(v for v in verses if v.verse_number == 6)
        assert [s[2] for s in spans[verse6.id]] == ["name:senum", "name:Amnor", "name:ezrom", "name:onti"]
        print("test_book_of_mormon_words: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_names_in_book_of_mormon_text_are_links() -> None:
    from PySide6.QtTest import QTest

    from scriptures.ui.reading_view import ReadingView, _link_spans

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)

        def chapter(book: str, number: int) -> int:
            return conn.execute(
                "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id "
                "WHERE b.name = ? AND c.chapter_number = ?", (book, number)
            ).fetchone()[0]

        helaman = chapter("Helaman", 1)
        verses = da.get_verses(conn, helaman)
        spans = _link_spans(conn, helaman, verses)
        verse3 = next(v for v in verses if v.verse_number == 3)
        assert [s[2] for s in spans[verse3.id]] == ["name:Pahoran", "name:Paanchi", "name:Pacumeni"]
        # Group forms resolve to their name.
        assert "name:Nephi" in [s[2] for s in spans[verses[0].id]]

        view = ReadingView(conn, helaman, "Helaman 1", verses, theme.get_reading_palette("day"), "Serif", 14)
        view.resize(1200, 800)
        view.show()
        QApplication.processEvents()
        body = view._body_widgets[verse3.id]
        paanchi = next(s for s in body._link_spans if s[2] == "name:Paanchi")
        cursor = body.textCursor()
        cursor.setPosition(paanchi[0] + 2)
        QTest.mouseClick(body.viewport(), Qt.MouseButton.LeftButton, pos=body.cursorRect(cursor).center())
        assert view._side_tabs.currentWidget() is view._word_study_panel
        assert view._word_study_panel._name_card is not None
        assert view._word_study_panel._input.text() == "Paanchi"
        print("test_names_in_book_of_mormon_text_are_links: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_bible_names_are_links() -> None:
    """Bible (and JST) names link to the Hebrew or Greek entry the KJV's
    word tags put behind them, with the name's meaning on hover."""
    from scriptures.ui.reading_view import ReadingView, _link_spans

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)

        def chapter(volume: str, book: str, number: int) -> int:
            return conn.execute(
                "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id JOIN volumes v ON v.id = b.volume_id "
                "WHERE v.slug = ? AND b.name = ? AND c.chapter_number = ?", (volume, book, number)
            ).fetchone()[0]

        # Meanings from the lexicon, following another form of the name
        # (Greek John -> Hebrew), a people to its land, or a definition.
        assert da.name_meaning(conn, "H85") == "father of a multitude"
        assert da.name_meaning(conn, "H3130") == "let him add"  # "(or perhaps ...)" trimmed
        assert da.name_meaning(conn, "G2491") == "Jehovah-favored"
        assert da.name_meaning(conn, "H6430") == "rolling, i.e. migratory"
        assert da.name_meaning(conn, "G5547") == "anointed"
        assert da.name_meaning(conn, "H175") == ""  # Aaron: of uncertain derivation

        genesis = chapter("holy-bible", "Genesis", 17)
        verses = da.get_verses(conn, genesis)
        spans = _link_spans(conn, genesis, verses)
        verse5 = next(v for v in verses if v.verse_number == 5)
        assert [s[2] for s in spans[verse5.id]] == [
            "strongs:H87|Abram|Genesis 17:5", "strongs:H85|Abraham|Genesis 17:5"
        ]
        assert spans[verse5.id][1][3].startswith("Abraham: father of a multitude")
        # Words the Bible also uses in lowercase aren't names: God, LORD, I.
        verse1 = next(v for v in verses if v.verse_number == 1)
        linked = [verse1.text[s[0]:s[1]] for s in spans[verse1.id]]
        assert "Abram" in linked and "LORD" not in linked and "God" not in linked and "I" not in linked
        # The JST links the names the KJV's same chapter tags.
        jst = chapter("inspired-version", "Genesis", 17)
        jst_verses = da.get_verses(conn, jst)
        jst_spans = _link_spans(conn, jst, jst_verses)
        assert any(s[2].startswith("strongs:H85|Abraham|") for spans_ in jst_spans.values() for s in spans_)
        # The Doctrine and Covenants has no names linked (yet).
        dc = conn.execute(
            "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id JOIN volumes v ON v.id = b.volume_id "
            "WHERE v.slug = 'doctrine-and-covenants' LIMIT 1"
        ).fetchone()[0]
        assert not any(_link_spans(conn, dc, da.get_verses(conn, dc)).values())

        # Clicking one opens its exact entry in Word Study.
        view = ReadingView(conn, genesis, "Genesis 17", verses, theme.get_reading_palette("day"), "Serif", 14)
        view._on_text_link_clicked("strongs:H85|Abraham|Genesis 17:5")
        panel = view._word_study_panel
        assert view._side_tabs.currentWidget() is panel
        assert panel._input.text() == "Abraham" and panel._exact == ["H85"]
        assert panel._entry._current == "H85"
        print("test_bible_names_are_links: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_pearl_of_great_price_names() -> None:
    """Names in Moses and Abraham are links with cards, like the Book of
    Mormon's; a spelling that's a name in both (Jershon) opens the card of
    the book being read; Joseph Smith--History isn't linked."""
    from scriptures.db import connect as connect_db
    from scriptures.ui.reading_view import _link_spans

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)

        def chapter(book: str, number: int) -> int:
            return conn.execute(
                "SELECT c.id FROM chapters c JOIN books b ON b.id = c.book_id JOIN volumes v ON v.id = b.volume_id "
                "WHERE v.slug = 'pearl-of-great-price' AND b.name = ? AND c.chapter_number = ?", (book, number)
            ).fetchone()[0]

        # Every name found has been researched.
        assert not conn.execute(
            "SELECT 1 FROM bom_names WHERE volume = 'pearl-of-great-price' AND tier = ''"
        ).fetchone()
        kokob = da.get_bom_name(conn, "Kokob", "pearl-of-great-price")
        assert kokob.tier == "defined" and kokob.meaning == "star" and kokob.volume == "pearl-of-great-price"
        assert da.get_bom_name(conn, "gnolaum", "pearl-of-great-price").kind == "word"
        assert da.get_bom_name(conn, "Mahujael", "pearl-of-great-price").strongs == ["H4232"]
        # One spelling, two books: each book's own card first.
        assert da.get_bom_name(conn, "Jershon", "pearl-of-great-price").reference == "Abraham 2:16"
        assert da.get_bom_name(conn, "Jershon", "book-of-mormon").reference == "Alma 27:22"
        assert da.get_bom_name(conn, "Jershon").reference == "Alma 27:22"
        # Shum, the land in Moses 7 - not the Nephite gold measure.
        shum = da.get_bom_name(conn, "Shum", "pearl-of-great-price")
        assert shum.kind == "name" and shum.reference == "Moses 7:5"
        assert da.get_bom_name(conn, "shum", "book-of-mormon").kind == "word"

        abraham3 = chapter("Abraham", 3)
        verses = da.get_verses(conn, abraham3)
        spans = _link_spans(conn, abraham3, verses)
        verse13 = next(v for v in verses if v.verse_number == 13)
        assert [s[2] for s in spans[verse13.id]] == ["name:Shinehah", "name:Kokob", "name:Olea", "name:Kokaubeam"]
        assert spans[verse13.id][1][3].startswith("Kokob: star")
        history = chapter("Joseph Smith--History", 1)
        assert not any(_link_spans(conn, history, da.get_verses(conn, history)).values())

        panel = WordStudyPanel(conn, volume="pearl-of-great-price")
        panel.look_up("Mahijah")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Pearl of Great Price name" in text and "Book of Giants" in text
        assert "scholars' suggestions" in text and "Mormon 9:32-34" not in text
        assert "onoma.lib.byu.edu/index.php/MAHIJAH" in text
        panel.look_up("Jershon")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Abraham 2:16" in text

        # An older database's names table (no volume column, name unique)
        # is recreated, to be refilled from the bundled copy.
        old = sqlite3.connect(tmp / "old.db")
        old.execute("CREATE TABLE bom_names (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, tier TEXT)")
        old.commit()
        old.close()
        upgraded = connect_db(tmp / "old.db")
        columns = {row[1] for row in upgraded.execute("PRAGMA table_info(bom_names)")}
        assert {"volume", "kind", "people"} <= columns
        upgraded.close()
        print("test_pearl_of_great_price_names: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_hebrew_calendar() -> None:
    from scriptures import hebrew_calendar as hc

    tmp = Path(tempfile.mkdtemp(prefix="scriptures-word-study-"))
    try:
        conn = _conn(tmp)
        # Every dated event in the Book of Mormon is found, and listed.
        found = set()
        for (text,) in conn.execute(
            "SELECT v.text FROM verses v JOIN chapters c ON c.id = v.chapter_id JOIN books b ON b.id = c.book_id "
            "JOIN volumes vol ON vol.id = b.volume_id WHERE vol.slug = 'book-of-mormon'"
        ):
            found.update((month, day) for _s, _e, month, day in hc.find_dates(text))
        assert found == {(d.month, d.day) for d in hc.BOM_DATES}, found
        assert hc.find_dates("in the first month, on the fourth day of the month")[0][2:] == (1, 4)
        assert hc.find_dates("the twelfth day, in the tenth month")[0][2:] == (10, 12)
        assert "Passover falls 10 days later, on the 14th" in hc.day_context(1, 4)
        assert "This is the day of the Day of Atonement" in hc.day_context(7, 10)
        # Holy days after Lehi (Purim, Hanukkah) are kept apart.
        assert all(h.after_lehi for h in hc.month(12).days if "Purim" in h.name)

        panel = WordStudyPanel(conn)
        panel.show_month(1, 4)
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Passover" in text and "3 Nephi 8:5" in text and 'href="H5212"' in text and 'href="month:2:0"' in text
        panel._follow_card_link("month:7:0")
        text = " ".join(label.text() for label in panel._name_card.findChildren(QLabel))
        assert "Day of Atonement" in text and "Rosh Hashanah" in text and "Alma 10:6" in text
        panel.look_up("the seventh month")
        assert type(panel._name_card).__name__ == "_MonthCard"
        # Biblical names carry their own notes (Lehi: "jawbone", Judges 15).
        lehi = da.get_bom_name(conn, "Lehi")
        assert lehi.meaning == "jawbone" and "Judges 15" in lehi.notes[0]
        print("test_hebrew_calendar: PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    app = QApplication.instance() or QApplication(sys.argv)
    test_look_up_shows_matches_and_the_best_entry()
    test_derivation_links_and_back()
    test_book_of_mormon_name_card()
    test_book_of_mormon_words()
    test_right_click_lookup_opens_the_tab()
    test_exact_word_in_a_verse()
    test_names_in_book_of_mormon_text_are_links()
    test_bible_names_are_links()
    test_pearl_of_great_price_names()
    test_hebrew_calendar()
    print("All Word Study tests passed.")
