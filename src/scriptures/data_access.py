"""Repository layer over the scripture database.

The UI talks to these functions, never to raw SQL directly - keeps the
query logic in one place and makes the UI layer easy to test/reason about
independent of the schema.
"""

from __future__ import annotations

import difflib
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass(frozen=True)
class Volume:
    id: int
    name: str
    slug: str


@dataclass(frozen=True)
class Testament:
    id: int
    volume_id: int
    name: str


@dataclass(frozen=True)
class Book:
    id: int
    name: str


@dataclass(frozen=True)
class Chapter:
    id: int
    chapter_number: int
    title: str | None = None
    speaker: str | None = None
    discourse_date: str | None = None


@dataclass(frozen=True)
class Verse:
    id: int
    verse_number: int
    text: str
    reference: str
    chapter_id: int


@dataclass(frozen=True)
class Note:
    id: int
    text: str
    verse_id: int | None
    chapter_id: int | None
    updated_at: str


@dataclass(frozen=True)
class JournalEntry:
    id: int
    entry_date: str  # ISO date, e.g. "2026-09-23"
    text: str
    verse_id: int | None
    chapter_id: int | None
    updated_at: str


@dataclass(frozen=True)
class JournalEntryResult:
    """A journal entry as listed for export - `reference` is the
    optional linked verse/chapter's own reference label, or "" if the
    entry has none."""

    id: int
    entry_date: str
    text: str
    reference: str


@dataclass(frozen=True)
class Tag:
    id: int
    name: str


@dataclass(frozen=True)
class Highlight:
    """A highlighted substring of a verse: verse.text[start_offset:end_offset]
    (a Python-slice-style [start, end) range), in one of three colors."""

    id: int
    verse_id: int
    color: str
    start_offset: int
    end_offset: int


@dataclass(frozen=True)
class Topic:
    id: int
    name: str
    slug: str
    description: str


@dataclass(frozen=True)
class TopicTalk:
    """Same metadata-only shape as citations.py's Citation - talk title,
    speaker, date, and its churchofjesuschrist.org URL, never talk text."""

    talk_title: str
    speaker: str
    date: str
    url: str


@dataclass(frozen=True)
class CrossReferenceTopic:
    id: int
    name: str


@dataclass(frozen=True)
class CrossReference:
    """One related passage for a chapter currently being read: the local
    verse range this entry covers (both None = the whole chapter),
    `related_reference` as a display string (e.g. "Isaiah 52:7-10"), and
    `related_chapter_id` to jump straight to that chapter - see
    get_cross_references for how "local" vs. "related" is decided.

    `topics` names the doctrine this pairing is actually about (e.g.
    Atonement, Faith), reusing the same Topical Guide topics shown
    elsewhere in the app - each clickable through to that topic's own
    detail view, same interaction as a chapter link."""

    verse_start: int | None
    verse_end: int | None
    related_reference: str
    related_chapter_id: int
    relationship: str
    topics: list[CrossReferenceTopic]
    note: str
    # Set only for the reader's own entries (user_cross_references - see
    # schema.sql), never for a curated one; also what the UI keys off of
    # to label an entry as "yours" and offer to remove it.
    user_id: int | None = None


@dataclass(frozen=True)
class NoteResult:
    """A note-search hit: `reference` is the verse's reference, or a
    "Book chapter_number" label for a chapter-level note."""

    id: int
    text: str
    chapter_id: int
    reference: str


@dataclass(frozen=True)
class TaggedItem:
    """One verse or chapter a tag is attached to."""

    chapter_id: int
    reference: str


@dataclass(frozen=True)
class ChapterMatch:
    chapter_id: int
    label: str


# Volumes outside the Standard Works that are in every database but shown
# only once the reader switches them on (Menu → Additional Books, or the
# Welcome window): slug -> (menu label, settings key). Off by default -
# also for anyone who had them showing in 2.3.0. While a volume is off it
# is left out of the library, keyword search, reference lookups (so plain
# AI search can't land there), cross-references, and the study index /
# AI search (study_index.collect_pieces, study_ask.gather_candidates).
# The text itself stays in the database, so switching one on is instant
# and needs no download. Notes, highlights and history already made in a
# volume are the reader's own and stay where they are.
OPTIONAL_VOLUMES: dict[str, tuple[str, str]] = {
    "apocrypha": ("Apocrypha", "show_apocrypha"),
    "other-ancient-texts": ("Other Ancient Texts (1 Enoch, Jasher)", "show_other_ancient_texts"),
}


def is_volume_shown(conn: sqlite3.Connection, slug: str) -> bool:
    if slug not in OPTIONAL_VOLUMES:
        return True
    return get_setting(conn, OPTIONAL_VOLUMES[slug][1]) == "true"


def set_volume_shown(conn: sqlite3.Connection, slug: str, shown: bool) -> None:
    set_setting(conn, OPTIONAL_VOLUMES[slug][1], "true" if shown else "false")


def hidden_volume_slugs(conn: sqlite3.Connection) -> set[str]:
    return {slug for slug in OPTIONAL_VOLUMES if not is_volume_shown(conn, slug)}


def _hidden_chapters_clause(conn: sqlite3.Connection, chapter_column: str) -> tuple[str, list]:
    """An " AND ..." SQL fragment (and its parameters) leaving out chapters
    in hidden volumes - empty when nothing is hidden."""
    hidden = sorted(hidden_volume_slugs(conn))
    if not hidden:
        return "", []
    return (
        f" AND {chapter_column} NOT IN (SELECT hc.id FROM chapters hc "
        "JOIN books hb ON hb.id = hc.book_id JOIN volumes hv ON hv.id = hb.volume_id "
        f"WHERE hv.slug IN ({','.join('?' * len(hidden))}))",
        hidden,
    )


def get_volumes(conn: sqlite3.Connection, include_hidden: bool = False) -> list[Volume]:
    """The library's volumes, in order - without the OPTIONAL_VOLUMES the
    reader hasn't switched on, unless `include_hidden`."""
    rows = conn.execute(
        "SELECT id, name, slug FROM volumes ORDER BY sort_order"
    ).fetchall()
    hidden = set() if include_hidden else hidden_volume_slugs(conn)
    return [Volume(r["id"], r["name"], r["slug"]) for r in rows if r["slug"] not in hidden]


def get_volume(conn: sqlite3.Connection, volume_id: int) -> Volume:
    r = conn.execute(
        "SELECT id, name, slug FROM volumes WHERE id = ?", (volume_id,)
    ).fetchone()
    return Volume(r["id"], r["name"], r["slug"])


def get_testaments(conn: sqlite3.Connection, volume_id: int) -> list[Testament]:
    """Returns an empty list for volumes with no testament tier
    (everything except the Bible)."""
    rows = conn.execute(
        "SELECT id, volume_id, name FROM testaments "
        "WHERE volume_id = ? ORDER BY sort_order",
        (volume_id,),
    ).fetchall()
    return [Testament(r["id"], r["volume_id"], r["name"]) for r in rows]


def get_testament(conn: sqlite3.Connection, testament_id: int) -> Testament:
    r = conn.execute(
        "SELECT id, volume_id, name FROM testaments WHERE id = ?", (testament_id,)
    ).fetchone()
    return Testament(r["id"], r["volume_id"], r["name"])


def get_books(
    conn: sqlite3.Connection, volume_id: int, testament_id: int | None = None
) -> list[Book]:
    if testament_id is not None:
        rows = conn.execute(
            "SELECT id, name FROM books "
            "WHERE volume_id = ? AND testament_id = ? ORDER BY sort_order",
            (volume_id, testament_id),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, name FROM books "
            "WHERE volume_id = ? AND testament_id IS NULL ORDER BY sort_order",
            (volume_id,),
        ).fetchall()
    return [Book(r["id"], r["name"]) for r in rows]


def get_book(conn: sqlite3.Connection, book_id: int) -> Book:
    r = conn.execute("SELECT id, name FROM books WHERE id = ?", (book_id,)).fetchone()
    return Book(r["id"], r["name"])


def get_chapters(conn: sqlite3.Connection, book_id: int) -> list[Chapter]:
    rows = conn.execute(
        "SELECT id, chapter_number, title, speaker, discourse_date FROM chapters "
        "WHERE book_id = ? ORDER BY chapter_number",
        (book_id,),
    ).fetchall()
    return [
        Chapter(r["id"], r["chapter_number"], r["title"], r["speaker"], r["discourse_date"])
        for r in rows
    ]


def get_chapter(conn: sqlite3.Connection, chapter_id: int) -> Chapter:
    r = conn.execute(
        "SELECT id, chapter_number, title, speaker, discourse_date FROM chapters WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    return Chapter(r["id"], r["chapter_number"], r["title"], r["speaker"], r["discourse_date"])


def get_verses(conn: sqlite3.Connection, chapter_id: int) -> list[Verse]:
    rows = conn.execute(
        "SELECT id, verse_number, text, reference, chapter_id FROM verses "
        "WHERE chapter_id = ? ORDER BY verse_number",
        (chapter_id,),
    ).fetchall()
    return [
        Verse(r["id"], r["verse_number"], r["text"], r["reference"], r["chapter_id"])
        for r in rows
    ]


def get_verse_by_reference(
    conn: sqlite3.Connection, book_name: str, chapter_number: int, verse_number: int
) -> Verse | None:
    """Look up a verse by book name + chapter + verse number (e.g. for the
    Scripture of the Day pool, which references verses this way rather
    than by id). None if it doesn't resolve to an actual verse."""
    r = conn.execute(
        "SELECT v.id, v.verse_number, v.text, v.reference, v.chapter_id "
        "FROM verses v "
        "JOIN chapters c ON c.id = v.chapter_id "
        "JOIN books b ON b.id = c.book_id "
        "WHERE b.name = ? AND c.chapter_number = ? AND v.verse_number = ?",
        (book_name, chapter_number, verse_number),
    ).fetchone()
    if not r:
        return None
    return Verse(r["id"], r["verse_number"], r["text"], r["reference"], r["chapter_id"])


def get_verse_by_loose_reference(
    conn: sqlite3.Connection, book_name: str, chapter_number: int, verse_number: int
) -> Verse | None:
    """Same lookup as get_verse_by_reference, but the book name is matched
    case-insensitively - for resolving a reference parsed out of free-form
    text (see ask.py) rather than one already known to be spelled exactly
    as this database stores it (e.g. the Scripture of the Day pool). Hidden
    volumes (OPTIONAL_VOLUMES) don't resolve."""
    hidden_sql, hidden_params = _hidden_chapters_clause(conn, "c.id")
    r = conn.execute(
        "SELECT v.id, v.verse_number, v.text, v.reference, v.chapter_id "
        "FROM verses v "
        "JOIN chapters c ON c.id = v.chapter_id "
        "JOIN books b ON b.id = c.book_id "
        "WHERE LOWER(b.name) = LOWER(?) AND c.chapter_number = ? AND v.verse_number = ?"
        + hidden_sql,
        (book_name, chapter_number, verse_number, *hidden_params),
    ).fetchone()
    if not r:
        return None
    return Verse(r["id"], r["verse_number"], r["text"], r["reference"], r["chapter_id"])


def get_chapter_by_loose_reference(
    conn: sqlite3.Connection, book_name: str, chapter_number: int
) -> Chapter | None:
    """Look up a whole chapter by book name (matched case-insensitively,
    same reasoning as get_verse_by_loose_reference) + chapter number, for
    a reference that names a chapter with no specific verse. Hidden volumes
    don't resolve."""
    hidden_sql, hidden_params = _hidden_chapters_clause(conn, "c.id")
    r = conn.execute(
        "SELECT c.id, c.chapter_number, c.title, c.speaker, c.discourse_date "
        "FROM chapters c JOIN books b ON b.id = c.book_id "
        "WHERE LOWER(b.name) = LOWER(?) AND c.chapter_number = ?" + hidden_sql,
        (book_name, chapter_number, *hidden_params),
    ).fetchone()
    if not r:
        return None
    return Chapter(r["id"], r["chapter_number"], r["title"], r["speaker"], r["discourse_date"])


def get_chapter_location(
    conn: sqlite3.Connection, chapter_id: int
) -> tuple[Volume, Testament | None, Book, Chapter] | None:
    """Walk chapter -> book -> volume/testament, for jumping straight to a
    chapter (e.g. from a search result) and still building a correct
    breadcrumb path."""
    r = conn.execute(
        "SELECT vol.id AS vol_id, vol.name AS vol_name, vol.slug AS vol_slug, "
        "t.id AS t_id, t.volume_id AS t_volume_id, t.name AS t_name, "
        "b.id AS b_id, b.name AS b_name, "
        "c.id AS c_id, c.chapter_number AS c_num "
        "FROM chapters c "
        "JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id "
        "LEFT JOIN testaments t ON t.id = b.testament_id "
        "WHERE c.id = ?",
        (chapter_id,),
    ).fetchone()
    if not r:
        return None
    volume = Volume(r["vol_id"], r["vol_name"], r["vol_slug"])
    testament = (
        Testament(r["t_id"], r["t_volume_id"], r["t_name"]) if r["t_id"] is not None else None
    )
    book = Book(r["b_id"], r["b_name"])
    chapter = Chapter(r["c_id"], r["c_num"])
    return volume, testament, book, chapter


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    r = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    conn.commit()


def get_device_id(conn: sqlite3.Connection) -> str:
    """This installation's permanent sync identity - see db.py's
    `_ensure_device_id`, which guarantees this is always present."""
    return get_setting(conn, "device_id")


def get_highlights(conn: sqlite3.Connection, chapter_id: int) -> dict[int, list[Highlight]]:
    """verse_id -> that verse's highlighted ranges (there can be more than
    one per verse), for drawing highlight backgrounds without an N+1
    query. Ordered by start_offset so callers can render them in text
    order without re-sorting."""
    rows = conn.execute(
        "SELECT h.id, h.verse_id, h.color, h.start_offset, h.end_offset "
        "FROM highlights h JOIN verses v ON v.id = h.verse_id "
        "WHERE v.chapter_id = ? AND h.deleted_at IS NULL ORDER BY h.start_offset",
        (chapter_id,),
    ).fetchall()
    by_verse: dict[int, list[Highlight]] = {}
    for r in rows:
        by_verse.setdefault(r["verse_id"], []).append(
            Highlight(r["id"], r["verse_id"], r["color"], r["start_offset"], r["end_offset"])
        )
    return by_verse


def add_highlight(
    conn: sqlite3.Connection, verse_id: int, color: str, start_offset: int, end_offset: int
) -> None:
    """Highlight verse.text[start_offset:end_offset] in this color. Ranges
    never overlap, so any existing range(s) intersecting this one are
    removed first - the newest selection always wins over what it covers."""
    _delete_overlapping(conn, verse_id, start_offset, end_offset)
    conn.execute(
        "INSERT INTO highlights (verse_id, color, start_offset, end_offset, updated_at) "
        "VALUES (?, ?, ?, ?, datetime('now'))",
        (verse_id, color, start_offset, end_offset),
    )
    conn.commit()


def clear_highlight_range(
    conn: sqlite3.Connection, verse_id: int, start_offset: int, end_offset: int
) -> None:
    """Remove whatever highlight range(s) intersect
    verse.text[start_offset:end_offset]."""
    _delete_overlapping(conn, verse_id, start_offset, end_offset)
    conn.commit()


def _delete_overlapping(
    conn: sqlite3.Connection, verse_id: int, start_offset: int, end_offset: int
) -> None:
    # Two [start, end) ranges overlap iff each starts before the other ends.
    # A soft delete (tombstone), not a real DELETE, so a sync partner that
    # hasn't merged yet still learns this range was removed - see sync.py.
    conn.execute(
        "UPDATE highlights SET deleted_at = datetime('now'), updated_at = datetime('now') "
        "WHERE verse_id = ? AND start_offset < ? AND end_offset > ? AND deleted_at IS NULL",
        (verse_id, end_offset, start_offset),
    )


def get_annotated_verse_ids(conn: sqlite3.Connection, chapter_id: int) -> set[int]:
    """Verse ids in this chapter that have a note and/or tag, for drawing
    indicator badges without an N+1 query per verse."""
    rows = conn.execute(
        "SELECT v.id FROM verses v WHERE v.chapter_id = ? AND ("
        "EXISTS (SELECT 1 FROM notes n WHERE n.verse_id = v.id AND n.deleted_at IS NULL) OR "
        "EXISTS (SELECT 1 FROM tag_assignments ta WHERE ta.verse_id = v.id AND ta.deleted_at IS NULL))",
        (chapter_id,),
    ).fetchall()
    return {r["id"] for r in rows}


def get_note(
    conn: sqlite3.Connection, *, verse_id: int | None = None, chapter_id: int | None = None
) -> Note | None:
    """The note attached to a verse or a chapter (exactly one of the two).
    The schema permits more than one row per target, but this app's UI
    only ever creates one and edits it in place, so the most recent wins
    if extra rows exist some other way."""
    column = "verse_id" if verse_id is not None else "chapter_id"
    target = verse_id if verse_id is not None else chapter_id
    r = conn.execute(
        f"SELECT id, text, verse_id, chapter_id, updated_at FROM notes "
        f"WHERE {column} = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1",
        (target,),
    ).fetchone()
    return Note(r["id"], r["text"], r["verse_id"], r["chapter_id"], r["updated_at"]) if r else None


def save_note(
    conn: sqlite3.Connection,
    text: str,
    *,
    verse_id: int | None = None,
    chapter_id: int | None = None,
) -> None:
    """Create or update the note attached to a verse or chapter."""
    existing = get_note(conn, verse_id=verse_id, chapter_id=chapter_id)
    if existing:
        conn.execute(
            "UPDATE notes SET text = ?, updated_at = datetime('now') WHERE id = ?",
            (text, existing.id),
        )
    else:
        conn.execute(
            "INSERT INTO notes (verse_id, chapter_id, text) VALUES (?, ?, ?)",
            (verse_id, chapter_id, text),
        )
    conn.commit()


def delete_note(conn: sqlite3.Connection, note_id: int) -> None:
    """Soft delete (tombstone), not a real DELETE, so a sync partner that
    hasn't merged yet still learns this note was removed - see sync.py."""
    conn.execute(
        "UPDATE notes SET deleted_at = datetime('now'), updated_at = datetime('now') "
        "WHERE id = ?",
        (note_id,),
    )
    conn.commit()


def get_journal_entry(conn: sqlite3.Connection, entry_date: str) -> JournalEntry | None:
    """The active (non-deleted) journal entry for `entry_date` (an ISO
    date string), or None if nothing's been written for that day yet."""
    r = conn.execute(
        "SELECT id, entry_date, text, verse_id, chapter_id, updated_at FROM journal_entries "
        "WHERE entry_date = ? AND deleted_at IS NULL",
        (entry_date,),
    ).fetchone()
    return (
        JournalEntry(r["id"], r["entry_date"], r["text"], r["verse_id"], r["chapter_id"], r["updated_at"])
        if r
        else None
    )


def save_journal_entry(
    conn: sqlite3.Connection,
    entry_date: str,
    text: str,
    *,
    verse_id: int | None = None,
    chapter_id: int | None = None,
) -> None:
    """Create or update the entry for `entry_date`. Looks up any existing
    row for that date directly (not via get_journal_entry, which filters
    out soft-deleted rows), so re-saving after a delete reuses that same
    row - entry_date is UNIQUE, so a second INSERT for a date that
    already has a (tombstoned) row would otherwise fail instead of just
    reactivating it."""
    existing = conn.execute(
        "SELECT id FROM journal_entries WHERE entry_date = ?", (entry_date,)
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE journal_entries SET text = ?, verse_id = ?, chapter_id = ?, "
            "updated_at = datetime('now'), deleted_at = NULL WHERE id = ?",
            (text, verse_id, chapter_id, existing["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO journal_entries (entry_date, text, verse_id, chapter_id) "
            "VALUES (?, ?, ?, ?)",
            (entry_date, text, verse_id, chapter_id),
        )
    conn.commit()


def delete_journal_entry(conn: sqlite3.Connection, entry_date: str) -> None:
    """Soft delete (tombstone), not a real DELETE - see sync.py."""
    conn.execute(
        "UPDATE journal_entries SET deleted_at = datetime('now'), updated_at = datetime('now') "
        "WHERE entry_date = ? AND deleted_at IS NULL",
        (entry_date,),
    )
    conn.commit()


def get_all_journal_entries(conn: sqlite3.Connection) -> list[JournalEntryResult]:
    """Every journal entry, oldest first, for exporting the whole set at
    once."""
    rows = conn.execute(
        "SELECT je.id, je.entry_date, je.text, "
        "COALESCE(v.reference, b.name || ' ' || c.chapter_number, '') AS reference "
        "FROM journal_entries je "
        "LEFT JOIN verses v ON v.id = je.verse_id "
        "LEFT JOIN chapters c ON c.id = COALESCE(v.chapter_id, je.chapter_id) "
        "LEFT JOIN books b ON b.id = c.book_id "
        "WHERE je.deleted_at IS NULL "
        "ORDER BY je.entry_date"
    ).fetchall()
    return [JournalEntryResult(r["id"], r["entry_date"], r["text"], r["reference"]) for r in rows]


def search_journal_entries(
    conn: sqlite3.Connection, query: str, limit: int = 40
) -> list[JournalEntryResult]:
    """Keyword search over journal entry text (FTS5) - mirrors
    search_notes exactly. A query matching only the linked verse/chapter's
    own scripture text, with no match in the entry's own wording, won't
    surface it - same "your own words, not what you linked to" behavior
    notes already have."""
    query = query.strip()
    if not query:
        return []
    rows = conn.execute(
        "SELECT je.id, je.entry_date, je.text, "
        "COALESCE(v.reference, b.name || ' ' || c.chapter_number, '') AS reference "
        "FROM journal_entries_fts "
        "JOIN journal_entries je ON je.id = journal_entries_fts.rowid "
        "LEFT JOIN verses v ON v.id = je.verse_id "
        "LEFT JOIN chapters c ON c.id = COALESCE(v.chapter_id, je.chapter_id) "
        "LEFT JOIN books b ON b.id = c.book_id "
        "WHERE journal_entries_fts MATCH ? AND je.deleted_at IS NULL "
        "ORDER BY rank LIMIT ?",
        (_fts_phrase(query), limit),
    ).fetchall()
    return [JournalEntryResult(r["id"], r["entry_date"], r["text"], r["reference"]) for r in rows]


def get_reference_label(
    conn: sqlite3.Connection, *, verse_id: int | None, chapter_id: int | None
) -> str | None:
    """A human-readable label ("Alma 32:21" or "Genesis 1") for an
    optional verse_id/chapter_id target, e.g. a journal entry's linked
    passage - None if neither is set."""
    if verse_id is None and chapter_id is None:
        return None
    r = conn.execute(
        "SELECT COALESCE(v.reference, b.name || ' ' || c.chapter_number) AS label "
        "FROM (SELECT ? AS verse_id, ? AS chapter_id) input "
        "LEFT JOIN verses v ON v.id = input.verse_id "
        "LEFT JOIN chapters c ON c.id = COALESCE(v.chapter_id, input.chapter_id) "
        "LEFT JOIN books b ON b.id = c.book_id",
        (verse_id, chapter_id),
    ).fetchone()
    return r["label"] if r else None


def get_tags(
    conn: sqlite3.Connection, *, verse_id: int | None = None, chapter_id: int | None = None
) -> list[Tag]:
    column = "verse_id" if verse_id is not None else "chapter_id"
    target = verse_id if verse_id is not None else chapter_id
    rows = conn.execute(
        f"SELECT t.id, t.name FROM tags t "
        f"JOIN tag_assignments ta ON ta.tag_id = t.id "
        f"WHERE ta.{column} = ? AND ta.deleted_at IS NULL ORDER BY t.name COLLATE NOCASE",
        (target,),
    ).fetchall()
    return [Tag(r["id"], r["name"]) for r in rows]


def add_tag(
    conn: sqlite3.Connection,
    name: str,
    *,
    verse_id: int | None = None,
    chapter_id: int | None = None,
) -> None:
    name = name.strip()
    if not name:
        return
    conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
    tag_id = conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()["id"]
    existing = conn.execute(
        "SELECT id, deleted_at FROM tag_assignments "
        "WHERE tag_id = ? AND verse_id IS ? AND chapter_id IS ?",
        (tag_id, verse_id, chapter_id),
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO tag_assignments (tag_id, verse_id, chapter_id, updated_at) "
            "VALUES (?, ?, ?, datetime('now'))",
            (tag_id, verse_id, chapter_id),
        )
    elif existing["deleted_at"] is not None:
        # Previously removed, re-added now - revive the same row (by its
        # natural key) rather than insert a duplicate.
        conn.execute(
            "UPDATE tag_assignments SET deleted_at = NULL, updated_at = datetime('now') "
            "WHERE id = ?",
            (existing["id"],),
        )
    conn.commit()


def remove_tag(
    conn: sqlite3.Connection,
    tag_id: int,
    *,
    verse_id: int | None = None,
    chapter_id: int | None = None,
) -> None:
    """Soft delete (tombstone), not a real DELETE, so a sync partner that
    hasn't merged yet still learns this tag was removed - see sync.py."""
    conn.execute(
        "UPDATE tag_assignments SET deleted_at = datetime('now'), updated_at = datetime('now') "
        "WHERE tag_id = ? AND verse_id IS ? AND chapter_id IS ? AND deleted_at IS NULL",
        (tag_id, verse_id, chapter_id),
    )
    conn.commit()


def _fts_phrase(query: str) -> str:
    """Wrap free-form user input as a single FTS5 phrase, so punctuation or
    stray operator-like characters (-, ", *) in what someone types can
    never produce an invalid MATCH query."""
    return '"' + query.strip().replace('"', '""') + '"'


def search_verses(conn: sqlite3.Connection, query: str, limit: int = 40) -> list[Verse]:
    """Keyword search over scripture text (FTS5), leaving out hidden
    volumes (OPTIONAL_VOLUMES)."""
    query = query.strip()
    if not query:
        return []
    hidden_sql, hidden_params = _hidden_chapters_clause(conn, "v.chapter_id")
    rows = conn.execute(
        "SELECT v.id, v.verse_number, v.text, v.reference, v.chapter_id "
        "FROM verses_fts JOIN verses v ON v.id = verses_fts.rowid "
        "WHERE verses_fts MATCH ?" + hidden_sql + " ORDER BY rank LIMIT ?",
        (_fts_phrase(query), *hidden_params, limit),
    ).fetchall()
    return [
        Verse(r["id"], r["verse_number"], r["text"], r["reference"], r["chapter_id"])
        for r in rows
    ]


def search_verse_references(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[Verse]:
    """Direct reference lookup, e.g. "John 3:16" - only runs for
    verse-shaped queries (containing a ":"), since a bare word would
    otherwise match almost every reference's book name."""
    query = query.strip()
    if not query or ":" not in query:
        return []
    hidden_sql, hidden_params = _hidden_chapters_clause(conn, "chapter_id")
    rows = conn.execute(
        "SELECT id, verse_number, text, reference, chapter_id FROM verses "
        "WHERE reference LIKE ?" + hidden_sql + " ORDER BY id LIMIT ?",
        (f"%{query}%", *hidden_params, limit),
    ).fetchall()
    return [
        Verse(r["id"], r["verse_number"], r["text"], r["reference"], r["chapter_id"])
        for r in rows
    ]


def search_chapters(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[ChapterMatch]:
    """Book/chapter name lookup, e.g. "Genesis 1" or just "Alma". Exact and
    prefix matches sort first, so searching "Genesis 1" surfaces that
    chapter before incidental substring hits like "Genesis 10"."""
    query = query.strip()
    if len(query) < 2:
        return []
    label_expr = "b.name || ' ' || c.chapter_number"
    hidden_sql, hidden_params = _hidden_chapters_clause(conn, "c.id")
    rows = conn.execute(
        f"SELECT c.id AS chapter_id, {label_expr} AS label FROM chapters c "
        f"JOIN books b ON b.id = c.book_id "
        f"WHERE {label_expr} LIKE ?{hidden_sql} "
        f"ORDER BY "
        f"CASE WHEN {label_expr} = ? THEN 0 "
        f"WHEN {label_expr} LIKE ? THEN 1 ELSE 2 END, "
        f"b.id, c.chapter_number LIMIT ?",
        (f"%{query}%", *hidden_params, query, f"{query}%", limit),
    ).fetchall()
    return [ChapterMatch(r["chapter_id"], r["label"]) for r in rows]


def search_notes(conn: sqlite3.Connection, query: str, limit: int = 40) -> list[NoteResult]:
    """Keyword search over note text (FTS5)."""
    query = query.strip()
    if not query:
        return []
    rows = conn.execute(
        "SELECT n.id, n.text, "
        "COALESCE(v.chapter_id, n.chapter_id) AS chapter_id, "
        "COALESCE(v.reference, b.name || ' ' || c.chapter_number) AS reference "
        "FROM notes_fts "
        "JOIN notes n ON n.id = notes_fts.rowid "
        "LEFT JOIN verses v ON v.id = n.verse_id "
        "LEFT JOIN chapters c ON c.id = n.chapter_id "
        "LEFT JOIN books b ON b.id = c.book_id "
        "WHERE notes_fts MATCH ? AND n.deleted_at IS NULL ORDER BY rank LIMIT ?",
        (_fts_phrase(query), limit),
    ).fetchall()
    return [NoteResult(r["id"], r["text"], r["chapter_id"], r["reference"]) for r in rows]


def get_all_notes(conn: sqlite3.Connection) -> list[NoteResult]:
    """Every note in the database, in canonical scripture order (volume ->
    book -> chapter -> verse), for exporting the whole set at once."""
    rows = conn.execute(
        "SELECT n.id, n.text, "
        "COALESCE(v.chapter_id, n.chapter_id) AS chapter_id, "
        "COALESCE(v.reference, b.name || ' ' || c.chapter_number) AS reference "
        "FROM notes n "
        "LEFT JOIN verses v ON v.id = n.verse_id "
        "JOIN chapters c ON c.id = COALESCE(v.chapter_id, n.chapter_id) "
        "JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id "
        "WHERE n.deleted_at IS NULL "
        "ORDER BY vol.sort_order, b.sort_order, c.chapter_number, "
        "COALESCE(v.verse_number, 0)"
    ).fetchall()
    return [NoteResult(r["id"], r["text"], r["chapter_id"], r["reference"]) for r in rows]


def search_tags_by_name(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[Tag]:
    query = query.strip()
    if len(query) < 2:
        return []
    rows = conn.execute(
        "SELECT id, name FROM tags WHERE name LIKE ? ORDER BY name COLLATE NOCASE LIMIT ?",
        (f"%{query}%", limit),
    ).fetchall()
    return [Tag(r["id"], r["name"]) for r in rows]


def get_tag_targets(conn: sqlite3.Connection, tag_id: int, limit: int = 100) -> list[TaggedItem]:
    """Every verse/chapter a tag is attached to, for showing what a
    matched tag actually points at."""
    rows = conn.execute(
        "SELECT COALESCE(v.chapter_id, ta.chapter_id) AS chapter_id, "
        "COALESCE(v.reference, b.name || ' ' || c.chapter_number) AS reference "
        "FROM tag_assignments ta "
        "LEFT JOIN verses v ON v.id = ta.verse_id "
        "LEFT JOIN chapters c ON c.id = ta.chapter_id "
        "LEFT JOIN books b ON b.id = c.book_id "
        "WHERE ta.tag_id = ? AND ta.deleted_at IS NULL ORDER BY reference LIMIT ?",
        (tag_id, limit),
    ).fetchall()
    return [TaggedItem(r["chapter_id"], r["reference"]) for r in rows]


def record_reading(conn: sqlite3.Connection, chapter_id: int, read_date: str) -> None:
    """Log today's date as read, for the reading streak (safe to call
    multiple times per day - read_date is UNIQUE, so we upsert), and log
    this visit for the "Resume Reading" history (see reading_history's
    schema comment on why that one's a plain insert, not an upsert)."""
    conn.execute(
        "INSERT INTO reading_log (read_date, chapter_id, updated_at) "
        "VALUES (?, ?, datetime('now')) "
        "ON CONFLICT(read_date) DO UPDATE SET "
        "chapter_id = excluded.chapter_id, updated_at = datetime('now')",
        (read_date, chapter_id),
    )
    conn.execute("INSERT INTO reading_history (chapter_id) VALUES (?)", (chapter_id,))
    conn.commit()


@dataclass(frozen=True)
class ReadingHistoryEntry:
    """One distinct chapter from the "Resume Reading" history - enough
    fields for the UI layer to build the same kind of label
    MainWindow._chapter_label already builds for cards/breadcrumbs
    (Section N for D&C, Speaker - Title for Journal of Discourses, etc.),
    plus the book name, since this list can span more than one book."""

    chapter_id: int
    volume_slug: str
    book_name: str
    chapter_number: int
    title: str | None
    speaker: str | None


def get_reading_history(conn: sqlite3.Connection, limit: int = 5) -> list[ReadingHistoryEntry]:
    """The `limit` most recently-read distinct chapters, most recent
    first - re-reading a chapter bumps it back to the top rather than
    adding a second entry for it."""
    rows = conn.execute(
        "SELECT c.id AS chapter_id, vol.slug AS volume_slug, b.name AS book_name, "
        "c.chapter_number, c.title, c.speaker, MAX(rh.read_at) AS last_read "
        "FROM reading_history rh "
        "JOIN chapters c ON c.id = rh.chapter_id "
        "JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id "
        "GROUP BY rh.chapter_id "
        "ORDER BY last_read DESC "
        "LIMIT ?",
        (limit,),
    ).fetchall()
    return [
        ReadingHistoryEntry(
            r["chapter_id"], r["volume_slug"], r["book_name"], r["chapter_number"], r["title"], r["speaker"]
        )
        for r in rows
    ]


def get_reading_streak(conn: sqlite3.Connection) -> int:
    """Consecutive days read, ending today - or ending yesterday if
    today hasn't been read yet, so the streak doesn't drop to zero the
    moment midnight passes before that day's reading happens."""
    rows = conn.execute("SELECT read_date FROM reading_log").fetchall()
    read_dates = {date.fromisoformat(r["read_date"]) for r in rows}
    if not read_dates:
        return 0

    cursor = date.today()
    if cursor not in read_dates:
        cursor -= timedelta(days=1)
        if cursor not in read_dates:
            return 0

    streak = 0
    while cursor in read_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


# ---------------------------------------------------------------------
# Topical guide (see schema.sql's comment above the topics tables, and
# scripts/build_topical_guide.py, which is the only thing that writes to
# them)
# ---------------------------------------------------------------------


def get_topics(conn: sqlite3.Connection) -> list[Topic]:
    rows = conn.execute(
        "SELECT id, name, slug, description FROM topics ORDER BY sort_order"
    ).fetchall()
    return [Topic(r["id"], r["name"], r["slug"], r["description"]) for r in rows]


def get_topic(conn: sqlite3.Connection, topic_id: int) -> Topic:
    r = conn.execute(
        "SELECT id, name, slug, description FROM topics WHERE id = ?", (topic_id,)
    ).fetchone()
    return Topic(r["id"], r["name"], r["slug"], r["description"])


def get_topic_verses(conn: sqlite3.Connection, topic_id: int) -> list[Verse]:
    """Joined by (volume slug, reference), not id (see topic_verses'
    schema comment - reference alone is ambiguous between Holy Bible and
    Joseph Smith Translation) - a stale pair that no longer matches any
    verse (e.g. an older writable database that hasn't synced in a book
    yet) is simply left out by this join rather than erroring."""
    rows = conn.execute(
        "SELECT v.id, v.verse_number, v.text, v.reference, v.chapter_id "
        "FROM topic_verses tv "
        "JOIN verses v ON v.reference = tv.reference "
        "JOIN chapters c ON c.id = v.chapter_id "
        "JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id AND vol.slug = tv.volume_slug "
        "WHERE tv.topic_id = ? ORDER BY tv.sort_order",
        (topic_id,),
    ).fetchall()
    return [
        Verse(r["id"], r["verse_number"], r["text"], r["reference"], r["chapter_id"])
        for r in rows
    ]


@dataclass(frozen=True)
class KeyPassage:
    """One of a topic's curated landmark passages (topic_key_verses) - a
    single verse or a range in one chapter, resolved to that chapter."""

    reference: str
    volume_slug: str
    chapter_id: int
    verse_start: int
    verse_end: int
    text: str


_KEY_RANGE_RE = re.compile(r"^(?P<book>.+?)\s+(?P<chapter>\d+):(?P<start>\d+)(?:-(?P<end>\d+))?$")


def get_topic_key_passages(conn: sqlite3.Connection, topic_id: int) -> list[KeyPassage]:
    """A topic's key passages, most central first, with their verse text
    joined. One that doesn't resolve (e.g. a book this database hasn't
    synced in yet) is left out, like get_topic_verses."""
    passages = []
    for row in conn.execute(
        "SELECT volume_slug, reference FROM topic_key_verses WHERE topic_id = ? ORDER BY sort_order",
        (topic_id,),
    ).fetchall():
        match = _KEY_RANGE_RE.match(row["reference"])
        if not match:
            continue
        start = int(match["start"])
        end = int(match["end"]) if match["end"] else start
        verses = conn.execute(
            "SELECT v.chapter_id, v.text FROM verses v JOIN chapters c ON c.id = v.chapter_id "
            "JOIN books b ON b.id = c.book_id JOIN volumes vol ON vol.id = b.volume_id "
            "WHERE vol.slug = ? AND b.name = ? AND c.chapter_number = ? "
            "AND v.verse_number BETWEEN ? AND ? ORDER BY v.verse_number",
            (row["volume_slug"], match["book"], int(match["chapter"]), start, end),
        ).fetchall()
        if not verses:
            continue
        passages.append(
            KeyPassage(
                row["reference"], row["volume_slug"], verses[0]["chapter_id"], start, end,
                " ".join(v["text"] for v in verses),
            )
        )
    return passages


@dataclass(frozen=True)
class LexiconEntry:
    """One original-language word (see lexicon_entries in schema.sql)."""

    strongs: str
    language: str
    lemma: str
    transliteration: str
    pronunciation: str
    derivation: str
    definition: str
    kjv_renderings: str
    gloss: str


_LEXICON_COLUMNS = (
    "strongs, language, lemma, transliteration, pronunciation, derivation, definition, "
    "kjv_renderings, gloss"
)


# A word, as scripts/import_strongs_tags.py counts them (word_tags stores
# a word's position among these).
WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")


def _word_tags(conn: sqlite3.Connection, volume_slug: str, reference: str) -> dict[int, list[str]]:
    row = conn.execute(
        "SELECT tags FROM word_tags WHERE volume_slug = ? AND reference = ?", (volume_slug, reference)
    ).fetchone()
    tags = {}
    for item in (row[0].split() if row else []):
        position, _, numbers = item.partition(":")
        tags[int(position)] = numbers.split(",")
    return tags


def get_word_strongs(
    conn: sqlite3.Connection, volume_slug: str, reference: str, text: str, offset: int
) -> list[str]:
    """The Strong's number(s) behind the word at character `offset` of a
    verse's `text` - [] if that word has none (a word the translators
    supplied, or one the JST added) or the verse isn't tagged. A JST verse
    borrows the tags of the KJV verse with the same reference, wherever its
    words match (see scripts/import_strongs_tags.py)."""
    words = list(WORD_RE.finditer(text))
    position = next((i for i, m in enumerate(words) if m.start() <= offset < m.end()), None)
    if position is None:
        return []
    if volume_slug == "inspired-version":
        # The KJV verse closest in wording - usually the same reference, but
        # the JST renumbers some chapters (Matthew 5), so its neighbours too.
        book, _, chapter_verse = reference.rpartition(" ")
        chapter, _, verse = chapter_verse.partition(":")
        ours = [m.group(0).lower() for m in words]
        best = (0.0, None, None)
        for r, kjv_text in conn.execute(
            "SELECT v.reference, v.text FROM verses v JOIN chapters c ON c.id = v.chapter_id "
            "JOIN books b ON b.id = c.book_id JOIN volumes vol ON vol.id = b.volume_id "
            "WHERE vol.slug = 'holy-bible' AND b.name = ? AND c.chapter_number = ? "
            "AND v.verse_number BETWEEN ? AND ?",
            (book, int(chapter), int(verse) - 4, int(verse) + 4),
        ):
            theirs = [w.lower() for w in WORD_RE.findall(kjv_text)]
            matcher = difflib.SequenceMatcher(None, ours, theirs, autojunk=False)
            if matcher.ratio() > best[0]:
                best = (matcher.ratio(), r, matcher)
        ratio, kjv_reference, matcher = best
        if ratio < 0.5:
            return []
        kjv_tags = _word_tags(conn, "holy-bible", kjv_reference)
        for op, i1, i2, j1, _j2 in matcher.get_opcodes():
            if op == "equal" and i1 <= position < i2:
                return kjv_tags.get(j1 + position - i1, [])
        return []
    return _word_tags(conn, volume_slug, reference).get(position, [])


@dataclass(frozen=True)
class NameLink:
    """A Bible name in a verse's text, linked to the lexicon entry behind
    it (see get_bible_name_links)."""

    start: int
    end: int
    word: str
    strongs: str
    meaning: str  # "father of a multitude", or "" if the lexicon gives none


# Derivation clauses that say where a name comes from rather than what it
# means ("from H6117", "of foreign origin") - see name_meaning().
_NOT_A_MEANING = re.compile(
    r"^(from|of |the same as|contracted|a primary|apparently|probably|or |rarely|a dual|by |compare|"
    r"corresponding|for |prolong|transliterated|in the sense|i\.e|a form|an? (?:Egyptian|Persian|Chaldee|foreign)|"
    r"patrial|patronymic|"
    r"partial|feminine|plural|masculine|dual|a derivative|a flower|intensive|reduplicated|causative)",
    re.IGNORECASE,
)
_BIBLE_LOWERCASE: set[str] | None = None


# A derivation that only points at the same name in another form or
# language ("of Hebrew origin (H3110)"), or a people's name at its land's
# ("patrial from H6429") - name_meaning() follows it. It also follows a
# reference to any other name ("probably from H1567" - Gilead, Galeed).
_SAME_NAME = re.compile(
    r"^(of (Hebrew|Chaldee|Aramaic) origin|a form of|the same\b|contracted for|an abbreviated form|"
    r"by contraction|an orthographical variation|another form|patrial|patronymic|or \S+; patronymic)",
    re.IGNORECASE,
)


def name_meaning(conn: sqlite3.Connection, strongs: str, _hops: int = 3) -> str:
    """What a Bible name means, from its Strong's entry - the derivation's
    last clause that's a meaning rather than a source: H85 "contracted
    from H1 ...; father of a multitude" -> "father of a multitude". A name
    that's only another form of one ("of Hebrew origin (H3110)" - Greek
    John) takes that one's meaning; a title whose definition starts with
    its meaning takes that (Christ: "anointed"). "" when Strong's gives
    none ("of uncertain derivation")."""
    row = conn.execute("SELECT derivation, definition FROM lexicon_entries WHERE strongs = ?", (strongs,)).fetchone()
    if row is None:
        return ""
    derivation, definition = (row[0] or "").strip(), (row[1] or "").strip()
    for clause in reversed([c.strip(" .") for c in derivation.split(";")]):
        # "let him add (or perhaps simply active participle adding)" -> "let him add"
        if len(clause) > 50:
            clause = re.split(r" \((?:or|i\.e\.)", clause, maxsplit=1)[0]
        if (clause and not _NOT_A_MEANING.match(clause) and not re.search(r"[HG]\d", clause)
                and len(clause) <= 50 and not clause.lower().startswith("a primitive")
                and clause.count("(") == clause.count(")") and not re.search(r"derivation|origin", clause)):
            return clause
    source = re.search(r"\b([HG]\d+)\b", derivation)
    target_is_name = source is not None and (conn.execute(
        "SELECT gloss FROM lexicon_entries WHERE strongs = ?", (source.group(1),)
    ).fetchone() or ("",))[0][:1].isupper()
    if _hops and source and source.group(1) != strongs and (_SAME_NAME.match(derivation) or target_is_name):
        found = name_meaning(conn, source.group(1), _hops - 1)
        if found:
            return found
    first = re.split(r"[,;]", definition, maxsplit=1)[0].strip(" .")
    if (first[:1].islower() and len(first) <= 30 and not re.search(r"[HG]\d", first)
            and not re.match(r"(a|an|the) ", first)):
        return first
    return ""


def _bible_lowercase(conn: sqlite3.Connection) -> set[str]:
    """Every word the Bible uses in lowercase - a capitalized word that's
    also among these ("God", "Lord", "Sin") isn't treated as a name."""
    global _BIBLE_LOWERCASE
    if _BIBLE_LOWERCASE is None:
        words: set[str] = set()
        for (text,) in conn.execute(
            "SELECT v.text FROM verses v JOIN chapters c ON c.id = v.chapter_id JOIN books b ON b.id = c.book_id "
            "JOIN volumes vol ON vol.id = b.volume_id WHERE vol.slug = 'holy-bible'"
        ):
            words.update(re.findall(r"(?<![A-Za-z-])[a-z][a-z]+\b", text))
        _BIBLE_LOWERCASE = words
    return _BIBLE_LOWERCASE


def get_bible_name_links(conn: sqlite3.Connection, volume_slug: str, verses: list) -> dict[int, list[NameLink]]:
    """Each verse's names (verse id -> NameLinks), for linking them in the
    reading view the way Book of Mormon names are. A name is a capitalized
    word whose Strong's tag (word_tags) is a lexicon entry with a
    capitalized gloss, and which the Bible never uses in lowercase. The JST
    has no tags of its own, so its verses link the names the KJV's same
    chapter tags, wherever the same spelling appears."""
    if volume_slug not in ("holy-bible", "inspired-version") or not verses:
        return {}
    lowercase = _bible_lowercase(conn)
    meanings: dict[str, str] = {}

    def is_name(word: str, strongs: str) -> bool:
        if len(word) < 2 or not word[0].isupper() or word.lower() in lowercase:
            return False
        row = conn.execute("SELECT gloss FROM lexicon_entries WHERE strongs = ?", (strongs,)).fetchone()
        return bool(row and row[0][:1].isupper())

    def meaning(strongs: str) -> str:
        if strongs not in meanings:
            meanings[strongs] = name_meaning(conn, strongs)
        return meanings[strongs]

    def tagged_names(reference: str, text: str) -> list[tuple[int, int, str, str]]:
        found = []
        tags = _word_tags(conn, "holy-bible", reference)
        for position, match in enumerate(WORD_RE.finditer(text)):
            numbers = [n for n in tags.get(position, []) if is_name(match.group(), n)]
            if numbers:
                found.append((match.start(), match.end(), match.group(), numbers[0]))
        return found

    links: dict[int, list[NameLink]] = {}
    if volume_slug == "holy-bible":
        for verse in verses:
            links[verse.id] = [NameLink(s, e, w, n, meaning(n)) for s, e, w, n in tagged_names(verse.reference, verse.text)]
        return links

    # JST: the spellings the KJV chapter tags as names -> their entry.
    book, _, chapter_verse = verses[0].reference.rpartition(" ")
    chapter = int(chapter_verse.partition(":")[0])
    spellings: dict[str, str] = {}
    for reference, text in conn.execute(
        "SELECT v.reference, v.text FROM verses v JOIN chapters c ON c.id = v.chapter_id "
        "JOIN books b ON b.id = c.book_id JOIN volumes vol ON vol.id = b.volume_id "
        "WHERE vol.slug = 'holy-bible' AND b.name = ? AND c.chapter_number = ?",
        (book, chapter),
    ):
        for _s, _e, word, strongs in tagged_names(reference, text):
            spellings.setdefault(word, strongs)
    for verse in verses:
        links[verse.id] = [
            NameLink(m.start(), m.end(), m.group(), spellings[m.group()], meaning(spellings[m.group()]))
            for m in WORD_RE.finditer(verse.text) if m.group() in spellings
        ]
    return links


def get_lexicon_entry(conn: sqlite3.Connection, strongs: str) -> LexiconEntry | None:
    row = conn.execute(
        f"SELECT {_LEXICON_COLUMNS} FROM lexicon_entries WHERE strongs = ?", (strongs.upper(),)
    ).fetchone()
    return LexiconEntry(*row) if row else None


@dataclass(frozen=True)
class BomName:
    """A Book of Mormon proper name - or, with kind "word", a Book of
    Mormon word like ziff or senine - and what's known of its meaning (see
    bom_names in schema.sql and scripts/build_bom_names.py). `tier` is
    "" for a name not yet researched."""

    name: str
    tier: str
    meaning: str
    reference: str
    strongs: list[str]
    proposals: list[dict]
    sources: list[list[str]]
    people: str = ""  # "jaredite", or "" for a Nephite/Lehite or biblical name
    notes: list[str] = field(default_factory=list)  # study notes: wordplay, titles
    related: list[list] = field(default_factory=list)  # [element, gloss, [names]]
    kind: str = "name"  # or "word"
    volume: str = "book-of-mormon"  # or "pearl-of-great-price"


def get_bom_name(conn: sqlite3.Connection, word: str, volume: str | None = None) -> BomName | None:
    """The Book of Mormon or Pearl of Great Price name (or word) a word
    is, matched case-insensitively against names and their other forms
    ("Nephites" -> Nephi) - `volume`'s entry first, when the same spelling
    is a name in both (Jershon), then the Book of Mormon's. A capitalized
    word that is a Bible name isn't taken for a Book of Mormon word:
    "Leah" in Genesis is Jacob's wife, not the silver measure "leah" of
    Alma 11:17."""
    word = word.strip()
    if not word:
        return None
    row = conn.execute(
        "SELECT name, tier, meaning, reference, strongs, proposals, sources, people, notes, related, kind, volume "
        "FROM bom_names WHERE LOWER(name) = LOWER(?) OR (',' || LOWER(forms) || ',') LIKE ? "
        # This volume's first, then the Book of Mormon's; a name before a
        # word that shares its spelling (Shum the land, shum the measure).
        "ORDER BY volume != ?, volume != 'book-of-mormon', kind = 'word'",
        (word, f"%,{word.lower()},%", volume or "book-of-mormon"),
    ).fetchone()
    if row is None:
        return None
    if row[10] == "word" and word != word.lower() and conn.execute(
        "SELECT 1 FROM lexicon_entries WHERE gloss = ?", (word,)
    ).fetchone():
        return None
    return BomName(
        row[0], row[1], row[2], row[3], [s for s in row[4].split(",") if s],
        json.loads(row[5] or "[]"), json.loads(row[6] or "[]"), row[7],
        json.loads(row[8] or "[]"), json.loads(row[9] or "[]"), row[10], row[11],
    )


def get_bom_name_links(conn: sqlite3.Connection, volume: str = "book-of-mormon") -> dict[str, tuple[str, str]]:
    """Every spelling of a name in `volume` as it appears in the text
    ("Zarahemla", "Nephites", "deseret") -> (the name, its short meaning),
    for marking names as links in the reading view."""
    links: dict[str, tuple[str, str]] = {}
    for name, meaning, forms in conn.execute("SELECT name, meaning, forms FROM bom_names WHERE volume = ?", (volume,)):
        for spelling in [name, *[f for f in forms.split(",") if f]]:
            links[spelling] = (name, meaning)
    return links


def _kjv_roots(word: str) -> list[str]:
    """Likely roots of an inflected KJV word, most likely first:
    "anointed" -> "anoint"; "loveth" -> "love"; "blessings" -> "blessing",
    "bless". A rough rule, not a stemmer - wrong guesses just find nothing."""
    roots = []
    for ending, replacements in (
        ("eth", ("e", "")), ("est", ("e", "")), ("ing", ("e", "")), ("ied", ("y",)),
        ("ed", ("", "e")), ("es", ("", "e")), ("s", ("",)),
    ):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            stem = word[: -len(ending)]
            roots.extend(stem + r for r in replacements)
            if ending in ("es", "s"):
                roots.extend(_kjv_roots(stem))
            break
    return [r for r in dict.fromkeys(roots) if r != word]


def search_lexicon(
    conn: sqlite3.Connection, query: str, limit: int = 10, preferred_language: str | None = None
) -> list[LexiconEntry]:
    """Lexicon entries for a short query: a Strong's number ("H4899"), or a
    word matched against each entry's gloss, KJV renderings, and
    transliteration - so "Messiah" finds mashiach (H4899) through its KJV
    rendering. Whole-word matches only ("anointed", not "anointing"):
    exact matches first (the gloss or the KJV's first rendering is the
    word itself), then glosses containing it, then other renderings.
    `preferred_language` ("hebrew" - Aramaic included - or "greek") puts
    that language's matches first: Greek reading the New Testament, Hebrew
    the Old."""
    query = query.strip()
    if re.fullmatch(r"[HhGg]\d{1,5}", query):
        entry = get_lexicon_entry(conn, query)
        return [entry] if entry else []
    words = re.findall(r"[A-Za-z]{3,}", query)
    if not words or len(words) > 3:
        return []
    phrase = " ".join(words).lower()
    # The phrase itself, then (for one word) its root with a common KJV
    # ending removed - "anointed" also finds Greek chrio, whose KJV
    # renderings say only "anoint". Root matches rank after exact ones.
    forms = [phrase] + (_kjv_roots(phrase) if len(words) == 1 else [])

    def first(text: str) -> str:
        # A verb's gloss reads "to anoint" - its word is "anoint".
        word = re.split(r"[,;:.]", text, maxsplit=1)[0].strip(" ()[]{}").lower()
        return word[3:] if word.startswith("to ") else word

    best: dict[str, tuple[int, LexiconEntry]] = {}
    for form_index, form in enumerate(forms):
        pattern = re.compile(rf"\b{re.escape(form)}\b", re.IGNORECASE)
        like = f"%{form}%"
        rows = conn.execute(
            f"SELECT {_LEXICON_COLUMNS} FROM lexicon_entries "
            "WHERE gloss LIKE ? OR kjv_renderings LIKE ? OR transliteration LIKE ?",
            (like, like, like),
        ).fetchall()
        offset = 0 if form_index == 0 else 4
        for row in rows:
            entry = LexiconEntry(*row)
            if first(entry.gloss) == form:
                rank = 0  # the word's own meaning: "sabbath" -> H7676
            elif first(entry.kjv_renderings) == form:
                rank = 1  # the KJV's main rendering: "Jehovah" -> H3068
            elif pattern.search(entry.gloss):
                rank = 2  # ...before compounds: "Jehovah-nissi"
            elif pattern.search(entry.kjv_renderings) or pattern.search(entry.transliteration):
                rank = 3
            else:
                continue
            rank += offset
            if entry.strongs not in best or rank < best[entry.strongs][0]:
                best[entry.strongs] = (rank, entry)
    scored = list(best.values())

    def other_language(entry: LexiconEntry) -> bool:
        if preferred_language is None:
            return False
        language = "hebrew" if entry.language == "aramaic" else entry.language
        return language != preferred_language

    # Ties: Hebrew before Greek (the Old Testament comes first), then by number.
    scored.sort(key=lambda item: (
        other_language(item[1]), item[0], item[1].strongs[0] != "H", int(item[1].strongs[1:])
    ))
    return [entry for _rank, entry in scored[:limit]]


def get_topic_talks(conn: sqlite3.Connection, topic_id: int) -> list[TopicTalk]:
    rows = conn.execute(
        "SELECT talk_title, speaker, date, url FROM topic_talks "
        "WHERE topic_id = ? ORDER BY sort_order",
        (topic_id,),
    ).fetchall()
    return [TopicTalk(r["talk_title"], r["speaker"], r["date"], r["url"]) for r in rows]


def _format_reference(book_name: str, chapter_number: int, verse_start: int | None, verse_end: int | None) -> str:
    if verse_start is None:
        return f"{book_name} {chapter_number}"
    if verse_end is None or verse_end == verse_start:
        return f"{book_name} {chapter_number}:{verse_start}"
    return f"{book_name} {chapter_number}:{verse_start}-{verse_end}"


def get_cross_references(conn: sqlite3.Connection, chapter_id: int) -> list[CrossReference]:
    """Every known parallel passage touching this chapter - a row matches
    if EITHER side names this chapter (see cross_references' schema
    comment on why volume/book/chapter, not chapter_id, identifies a
    side), with the other side returned regardless of which one matched,
    resolved to that other chapter's own chapter_id for navigation. A row
    whose other side isn't present in this database yet (e.g. an older
    writable copy that hasn't synced in that book) is simply left out,
    the same tolerance get_topic_verses already has.

    The curated entries come first, in their own sort_order, followed by
    any the reader added themselves (user_cross_references), oldest
    first - relationship "user", no topics, and user_id set."""
    location = get_chapter_location(conn, chapter_id)
    if location is None:
        return []
    volume, _testament, book, chapter = location
    this_side = (volume.slug, book.name, chapter.chapter_number)
    hidden = hidden_volume_slugs(conn)

    curated_rows = conn.execute(
        "SELECT * FROM cross_references "
        "WHERE (volume_slug = ? AND book_name = ? AND chapter_number = ?) "
        "   OR (related_volume_slug = ? AND related_book_name = ? AND related_chapter_number = ?) "
        "ORDER BY sort_order",
        this_side + this_side,
    ).fetchall()
    user_rows = conn.execute(
        "SELECT * FROM user_cross_references "
        "WHERE deleted_at IS NULL AND ("
        "   (volume_slug = ? AND book_name = ? AND chapter_number = ?) "
        "   OR (related_volume_slug = ? AND related_book_name = ? AND related_chapter_number = ?)) "
        "ORDER BY created_at, id",
        this_side + this_side,
    ).fetchall()

    results = []
    for row in curated_rows:
        oriented = _orient_cross_reference_row(conn, row, this_side, hidden)
        if oriented is None:
            continue
        local_start, local_end, related_reference, related_chapter_id = oriented
        results.append(
            CrossReference(
                verse_start=local_start,
                verse_end=local_end,
                related_reference=related_reference,
                related_chapter_id=related_chapter_id,
                relationship=row["relationship"],
                topics=_resolve_topic_slugs(conn, row["topic_slugs"]),
                note=row["note"],
            )
        )
    for row in user_rows:
        oriented = _orient_cross_reference_row(conn, row, this_side, hidden)
        if oriented is None:
            continue
        local_start, local_end, related_reference, related_chapter_id = oriented
        results.append(
            CrossReference(
                verse_start=local_start,
                verse_end=local_end,
                related_reference=related_reference,
                related_chapter_id=related_chapter_id,
                relationship="user",
                topics=[],
                note=row["note"],
                user_id=row["id"],
            )
        )
    return results


def _orient_cross_reference_row(
    conn: sqlite3.Connection, row: sqlite3.Row, this_side: tuple[str, str, int],
    hidden: set[str] = frozenset(),
) -> tuple[int | None, int | None, str, int] | None:
    """For a cross_references/user_cross_references row (same column
    shape), whichever side is NOT `this_side` (volume slug, book name,
    chapter number) is "the other one": returns this side's own verse
    range, the other side's display reference, and the other side's local
    chapter_id - or None if the other side's chapter isn't in this
    database (see get_cross_references), or is in a `hidden` volume
    (OPTIONAL_VOLUMES the reader hasn't switched on)."""
    is_primary_side = (row["volume_slug"], row["book_name"], row["chapter_number"]) == this_side
    if is_primary_side:
        local_start, local_end = row["verse_start"], row["verse_end"]
        other_volume_slug = row["related_volume_slug"]
        other_book_name = row["related_book_name"]
        other_chapter_number = row["related_chapter_number"]
        other_start, other_end = row["related_verse_start"], row["related_verse_end"]
    else:
        local_start, local_end = row["related_verse_start"], row["related_verse_end"]
        other_volume_slug = row["volume_slug"]
        other_book_name = row["book_name"]
        other_chapter_number = row["chapter_number"]
        other_start, other_end = row["verse_start"], row["verse_end"]

    if other_volume_slug in hidden:
        return None
    other_chapter = conn.execute(
        "SELECT c.id FROM chapters c "
        "JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id "
        "WHERE vol.slug = ? AND b.name = ? AND c.chapter_number = ?",
        (other_volume_slug, other_book_name, other_chapter_number),
    ).fetchone()
    if other_chapter is None:
        return None
    related_reference = _format_reference(other_book_name, other_chapter_number, other_start, other_end)
    return local_start, local_end, related_reference, other_chapter["id"]


def find_chapter_for_reference(
    conn: sqlite3.Connection, book_name: str, chapter_number: int
) -> int | None:
    """The chapter_id for a typed-in book name (matched case-insensitively)
    + chapter number, for the reader's own cross-references. Unlike
    get_chapter_by_loose_reference, a book name that exists in more than
    one volume - the Joseph Smith Translation reuses the King James
    Bible's own book names - deterministically resolves to the earliest
    volume (i.e. the Holy Bible over the JST), rather than whichever row
    SQLite happens to return first."""
    r = conn.execute(
        "SELECT c.id FROM chapters c "
        "JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id "
        "WHERE LOWER(b.name) = LOWER(?) AND c.chapter_number = ? "
        "ORDER BY vol.sort_order LIMIT 1",
        (book_name, chapter_number),
    ).fetchone()
    return r["id"] if r else None


def get_chapter_verse_count(conn: sqlite3.Connection, chapter_id: int) -> int:
    r = conn.execute(
        "SELECT MAX(verse_number) AS n FROM verses WHERE chapter_id = ?", (chapter_id,)
    ).fetchone()
    return r["n"] or 0


def add_user_cross_reference(
    conn: sqlite3.Connection,
    chapter_id: int,
    verse_start: int | None,
    verse_end: int | None,
    related_chapter_id: int,
    related_verse_start: int | None,
    related_verse_end: int | None,
    note: str = "",
) -> None:
    """Save one of the reader's own cross-references between two passages
    (each a chapter_id plus an optional verse range - both None for the
    whole chapter). A single-verse range is stored with verse_end NULL,
    the same convention cross_references already uses. Re-adding a pair
    that already exists (even a removed one) updates that same row's note
    and restores it rather than inserting a duplicate, so sync.py only
    ever sees one record per pair."""
    if verse_end == verse_start:
        verse_end = None
    if related_verse_end == related_verse_start:
        related_verse_end = None
    this_side = get_chapter_location(conn, chapter_id)
    other_side = get_chapter_location(conn, related_chapter_id)
    if this_side is None or other_side is None:
        raise ValueError("Both passages must be chapters in this database")
    key = (
        this_side[0].slug, this_side[2].name, this_side[3].chapter_number, verse_start, verse_end,
        other_side[0].slug, other_side[2].name, other_side[3].chapter_number,
        related_verse_start, related_verse_end,
    )
    existing = conn.execute(
        "SELECT id FROM user_cross_references WHERE "
        "volume_slug = ? AND book_name = ? AND chapter_number = ? "
        "AND verse_start IS ? AND verse_end IS ? "
        "AND related_volume_slug = ? AND related_book_name = ? AND related_chapter_number = ? "
        "AND related_verse_start IS ? AND related_verse_end IS ?",
        key,
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE user_cross_references SET note = ?, updated_at = datetime('now'), "
            "deleted_at = NULL WHERE id = ?",
            (note, existing["id"]),
        )
    else:
        conn.execute(
            "INSERT INTO user_cross_references "
            "(volume_slug, book_name, chapter_number, verse_start, verse_end, "
            "related_volume_slug, related_book_name, related_chapter_number, "
            "related_verse_start, related_verse_end, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            key + (note,),
        )
    conn.commit()


def delete_user_cross_reference(conn: sqlite3.Connection, user_cross_reference_id: int) -> None:
    """Soft delete (tombstone), same reason as delete_note."""
    conn.execute(
        "UPDATE user_cross_references SET deleted_at = datetime('now'), updated_at = datetime('now') "
        "WHERE id = ?",
        (user_cross_reference_id,),
    )
    conn.commit()


def _resolve_topic_slugs(conn: sqlite3.Connection, topic_slugs: str) -> list[CrossReferenceTopic]:
    """A slug with no matching topic (e.g. an older writable database that
    hasn't synced in a newer topic yet) is simply left out, the same
    tolerance get_topic_verses already has for a stale reference."""
    slugs = [s.strip() for s in topic_slugs.split(",") if s.strip()]
    if not slugs:
        return []
    topics = []
    for slug in slugs:
        row = conn.execute("SELECT id, name FROM topics WHERE slug = ?", (slug,)).fetchone()
        if row is not None:
            topics.append(CrossReferenceTopic(row["id"], row["name"]))
    return topics
