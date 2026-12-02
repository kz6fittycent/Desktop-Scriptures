"""Build (or refresh) the names table - each proper name in the Book of
Mormon and the Pearl of Great Price with what's known of its meaning,
labeled by how confident that meaning is - into data/scriptures.db's
bom_names table (named before the Pearl of Great Price joined it; each
row's `volume` says which book of scripture it belongs to, so Jershon
the Nephite land and Jershon on Abraham's road are separate cards).

    python3 scripts/build_bom_names.py [path-to-db]

TIERS (shown to readers as labels - see ui/word_study_panel.py):

- defined     The Book of Mormon itself gives the meaning ("Irreantum,
              which, being interpreted, is many waters" - 1 Nephi 17:5).
- biblical    The same name appears in the Bible; its Strong's Hebrew/
              Greek entry (linked, when the lexicon spells it the same
              way) gives the derivation. Found automatically.
- hebrew_root A clear match to a Hebrew word in the lexicon, proposed by
              scholars (curated below, sources linked).
- proposed    A scholarly suggestion with lower confidence (curated).
- unknown     Checked; no credible proposal (curated).

WORDS: a few curated entries aren't names but Book of Mormon words with
no English equivalent - ziff, cureloms, neas, and the Nephite weights
and measures of Alma 11 (senine, limnah, onti...). They carry "kind":
"word", are keyed in lowercase as the text spells them (so "leah", the
silver measure, isn't mistaken for Leah in Genesis), and their card says
"word" rather than "name". The measures are "defined": Alma 11 gives
each one's value, though not its origin.

PEARL OF GREAT PRICE: names from Moses, Abraham, and Joseph
Smith--Matthew, found the same way. Biblical ones link their lexicon
entry; the rest (Mahijah, Kolob, Elkenah...) are curated in
scripts/pgp_names_curated.json, most from the Onomasticon, which covers
them too. Abraham defines several itself (Kokob, "star" - Abraham 3:13).

A name with none of these has no entry yet - "not yet researched" - which
is not the same claim as "unknown".

Every non-defined, non-biblical entry carries the reminder of Mormon
9:32-34: the Nephites altered their language "according to our manner of
speech", so proposed meanings are suggestions, not certainties.

SOURCES: meanings are written here in this project's own short words,
with every source linked - never copied text (the same practice as for
General Conference talks). The principal source is BYU's Book of Mormon
Onomasticon (onoma.lib.byu.edu), which gathers the scholarly proposals;
every name, researched here or not, links to its Onomasticon page.

NAME EXTRACTION: capitalized words in the Book of Mormon that never
appear as ordinary lowercase words in the Book of Mormon or Bible (a
hyphenated compound like "Ramath-lehi" doesn't count as lowercase use,
and a hyphenated name keeps its lowercase parts - "Maher-shalal-hash-baz"),
with group forms ("Nephites", "Lamanitish") folded into their base name
and a few non-names excluded.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from scriptures.data_access import search_lexicon  # noqa: E402
from scriptures.db import compact, connect  # noqa: E402

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "scriptures.db"
ONOMASTICON = "https://onoma.lib.byu.edu/index.php/"
# Names whose Onomasticon page has another title. Every other name's page
# is its name in capitals (all checked to exist, October 2026).
ONOMASTICON_PAGES = {
    "Amalekite": "AMALEKITES", "senum": "SENUM(S)", "ezrom": "EZROM/EZRUM", "onti": "ONTI(ES)",
}

# Capitalized words that aren't names of people or places.
NOT_NAMES = {
    "Bible", "Savior", "Wherewithal", "Christ", "Christs", "Christians", "Messiah", "Gentile",
    "Gentiles", "Hebrew", "Alpha", "Omega", "Lucifer", "Satan", "Raca", "Jehovah", "Jew", "Jews",
    "Anti-Christ", "Arabian", "Hosanna",
    # Verse-opening words never used in lowercase anywhere.
    "Associate", "Deniest", "Imagining",
}

# Names that are also Nephite money words (lowercase in Alma 11), kept
# even though the lowercase-word rule would drop them.
ALSO_WORDS = {"Shiblon", "Amnor"}

# Group/adjective forms -> the name they come from.
FORMS = {
    "Nephites": "Nephi", "Nephite": "Nephi", "Lamanites": "Laman", "Lamanite": "Laman",
    "Lamanitish": "Laman", "Zoramites": "Zoram", "Zoramite": "Zoram", "Amlicites": "Amlici",
    "Ammonihahites": "Ammonihah", "Amalickiahites": "Amalickiah", "Amulonites": "Amulon",
    "Jaredites": "Jared", "Jacobites": "Jacob", "Josephites": "Joseph", "Lemuelites": "Lemuel",
    "Ishmaelites": "Ishmael", "Ishmaelitish": "Ishmael", "Nehors": "Nehor", "Lehies": "Lehi",
    "Amalekites": "Amalekite", "Ammonites": "Ammon", "Egyptians": "Egypt", "Egyptian": "Egypt",
    "Israelites": "Israel", "Syrians": "Syria", "Assyrian": "Assyria", "Chaldeans": "Chaldees",
    "Anti-Nephi-Lehies": "Anti-Nephi-Lehi",
}

# Pearl of Great Price group forms -> their name.
PGP_FORMS = {
    "Canaanites": "Canaan", "Chaldeans": "Chaldea", "Chaldean": "Chaldea", "Egyptians": "Egypt",
    "Egyptian": "Egypt", "Pharaohs": "Pharaoh",
}

# Hand-curated entries (scripts/bom_names_curated.json, pgp_names_curated.json).
# "reference" is where the text defines it (defined) or a representative
# occurrence. Proposals: most likely first, in our own words; a Strong's
# number in "origin" links to that lexicon entry ("strongs" links entries
# outright - Sechem, Shechem). A proponent is named only where the source
# names them (the Onomasticon's initials - JH, JAT, RFS... - are spelled
# out from its Scholars page). "onomasticon": false where the Onomasticon
# has no page for it.
def _curated(file_name: str) -> dict:
    return json.loads((PROJECT_ROOT / "scripts" / file_name).read_text(encoding="utf-8"))


_BOM_FILE = _curated("bom_names_curated.json")
_PGP_FILE = _curated("pgp_names_curated.json")
CURATED: dict[str, dict] = _BOM_FILE["names"]
# Names sharing consonants or an element ("m-l-k", "ze-"): Hebrew of Lehi's
# day was written without vowels, so shared consonants may mean a shared
# root. Each member's card lists the others.
FAMILIES: list[dict] = _BOM_FILE["families"]

# Each volume whose names get cards. The Pearl of Great Price's are from
# Moses, Abraham, and Joseph Smith--Matthew; Joseph Smith--History's
# modern names (Palmyra, Cowdery) aren't linked. Every Book of Mormon name
# links its Onomasticon page; a Pearl of Great Price name only when curated
# (the Onomasticon covers its own names, not its biblical ones).
VOLUMES = {
    "book-of-mormon": {
        "books": None, "forms": FORMS, "curated": CURATED, "families": FAMILIES, "onomasticon": "all",
    },
    "pearl-of-great-price": {
        "books": ("Moses", "Abraham", "Joseph Smith--Matthew"), "forms": PGP_FORMS,
        "curated": _PGP_FILE["names"], "families": [], "onomasticon": "curated",
    },
}

STRONGS_RE = re.compile(r"\b[HG]\d{1,4}\b")
TIERS = ("defined", "biblical", "hebrew_root", "proposed", "unknown")


def _texts(conn: sqlite3.Connection, volume_slug: str, books: tuple | None = None) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT v.reference, v.text, b.name FROM verses v JOIN chapters c ON c.id = v.chapter_id "
        "JOIN books b ON b.id = c.book_id JOIN volumes vol ON vol.id = b.volume_id "
        "WHERE vol.slug = ? ORDER BY v.id",
        (volume_slug,),
    ).fetchall()
    return [(ref, text) for ref, text, book in rows if books is None or book in books]


def extract_names(conn: sqlite3.Connection, volume_slug: str = "book-of-mormon") -> dict[str, dict]:
    """Base name -> {"forms": [...], "first": reference, "count": n}. A
    word used in lowercase in this volume or the Bible isn't a name (so
    the land of Shum in Moses 7 counts, though "shum" is a Nephite
    measure)."""
    config = VOLUMES[volume_slug]
    texts = _texts(conn, volume_slug, config["books"])
    bible = _texts(conn, "holy-bible")
    lowercase = set()
    for _ref, text in _texts(conn, volume_slug) + bible:
        # A lowercase word on its own - not the tail of a hyphenated
        # place name like "Ramath-lehi".
        lowercase.update(re.findall(r"(?<![A-Za-z-])[a-z][a-z]+\b", text))
    found: dict[str, dict] = {}
    for reference, text in texts:
        for match in re.finditer(r"\b[A-Z][a-z]+(?:-[A-Za-z][a-z]+)*\b", text):
            word = match.group(0)
            if (word.lower() in lowercase and word not in ALSO_WORDS) or word in NOT_NAMES:
                continue
            # Sentence-initial capitals of ordinary words were filtered by
            # the lowercase check; names stay.
            base = config["forms"].get(word, word)
            entry = found.setdefault(base, {"forms": set(), "first": reference, "count": 0})
            entry["forms"].add(word)
            entry["count"] += 1
    return found


def biblical_strongs(conn: sqlite3.Connection, name: str) -> list[str]:
    """Lexicon entries that are this very name: its gloss or the KJV's
    first rendering is the name (Hebrew before Greek)."""
    def first(text: str) -> str:
        return re.split(r"[,;:.]", text, maxsplit=1)[0].strip(" ()[]{}").lower()

    return [
        e.strongs for e in search_lexicon(conn, name)
        if first(e.gloss) == name.lower() or first(e.kjv_renderings) == name.lower()
    ][:3]


def in_bible(conn: sqlite3.Connection, name: str) -> bool:
    """The name occurs, capitalized, in the Bible's text - Isaiah's place
    names quoted in 2 Nephi (Calno, Aiath) whose Strong's spelling differs."""
    return conn.execute(
        "SELECT 1 FROM verses v JOIN chapters c ON c.id = v.chapter_id JOIN books b ON b.id = c.book_id "
        "JOIN volumes vol ON vol.id = b.volume_id WHERE vol.slug = 'holy-bible' AND v.text GLOB ? LIMIT 1",
        (f"*{name}*",),
    ).fetchone() is not None and any(
        re.search(rf"\b{re.escape(name)}\b", r[0])
        for r in conn.execute(
            "SELECT v.text FROM verses v JOIN chapters c ON c.id = v.chapter_id JOIN books b ON b.id = c.book_id "
            "JOIN volumes vol ON vol.id = b.volume_id WHERE vol.slug = 'holy-bible' AND v.text GLOB ?",
            (f"*{name}*",),
        )
    )


def build_volume(conn: sqlite3.Connection, volume_slug: str) -> list[tuple]:
    """The bom_names rows for one volume's names and words."""
    config = VOLUMES[volume_slug]
    curated_names: dict[str, dict] = config["curated"]
    where = "the Book of Mormon" if volume_slug == "book-of-mormon" else "the Pearl of Great Price"
    names = extract_names(conn, volume_slug)
    texts = _texts(conn, volume_slug, config["books"])
    for name in curated_names:
        if name in names:
            continue
        # Some defined words are lowercase in the text ("carry with them
        # deseret" - Ether 2:3), so never picked up as capitalized names.
        pattern = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
        hits = [ref for ref, text in texts if pattern.search(text)]
        if not hits:
            raise SystemExit(f"Curated name {name!r} wasn't found in the text of {where}")
        names[name] = {"forms": {name.lower()} - {name}, "first": hits[0], "count": len(hits)}
    for name, curated in curated_names.items():
        # Other spellings: plurals ("senums"), and lowercase money uses of
        # a name ("an amnor of silver"). Each must be in the text as given.
        for form in curated.get("forms", []):
            if not any(re.search(rf"\b{re.escape(form)}\b", text) for _ref, text in texts):
                raise SystemExit(f"{name}: form {form!r} isn't in the text of {where}")
            names[name]["forms"].add(form)
    related: dict[str, list] = {}
    for family in config["families"]:
        for member in family["names"]:
            if member not in names:
                raise SystemExit(f"Family {family['element']}: {member!r} isn't a name in {where}")
            others = [n for n in family["names"] if n != member]
            related.setdefault(member, []).append([family["element"], family["gloss"], others])
    rows = []
    for name in sorted(names):
        family_json = json.dumps(related.get(name, []), ensure_ascii=False)
        info = names[name]
        curated = curated_names.get(name)
        page = (curated or {}).get("onomasticon_page") or ONOMASTICON_PAGES.get(name, name.upper())
        wants_page = config["onomasticon"] == "all" or (curated and curated.get("onomasticon", True))
        onomasticon = [[f"Book of Mormon Onomasticon: {page}", ONOMASTICON + page]] if wants_page else []
        strongs = biblical_strongs(conn, name)
        forms = ",".join(sorted(info["forms"] - {name}))
        if curated:
            tier = curated["tier"]
            assert tier in TIERS, (name, tier)
            linked = list(curated.get("strongs", []))
            linked += [n for p in curated.get("proposals", []) for n in STRONGS_RE.findall(p.get("origin", ""))]
            cited = linked + [n for text in curated.get("notes", []) for n in STRONGS_RE.findall(text)]
            cited += [n for _element, gloss, _others in related.get(name, []) for n in STRONGS_RE.findall(gloss)]
            for number in cited:
                if not conn.execute("SELECT 1 FROM lexicon_entries WHERE strongs = ?", (number,)).fetchone():
                    raise SystemExit(f"{name}: {number} isn't in the lexicon")
            linked = list(dict.fromkeys(linked)) or strongs
            rows.append((
                name, tier, curated.get("meaning", ""), curated.get("reference", info["first"]),
                ",".join(linked), json.dumps(curated.get("proposals", []), ensure_ascii=False),
                json.dumps(curated.get("sources", []) + onomasticon, ensure_ascii=False),
                forms, curated.get("people", ""),
                json.dumps(curated.get("notes", []), ensure_ascii=False), family_json,
                curated.get("kind", "name"), volume_slug,
            ))
        elif strongs or in_bible(conn, name):
            rows.append((name, "biblical", "", info["first"], ",".join(strongs), "[]", json.dumps(onomasticon),
                         forms, "", "[]", family_json, "name", volume_slug))
        else:
            # Not yet researched: kept so its forms resolve, with no tier.
            rows.append((name, "", "", info["first"], "", "[]", json.dumps(onomasticon),
                         forms, "", "[]", family_json, "name", volume_slug))
    return rows


def build(conn: sqlite3.Connection) -> dict[str, Counter]:
    """Every volume's rows, replacing what bom_names held. Returns each
    volume's count by tier."""
    rows = {slug: build_volume(conn, slug) for slug in VOLUMES}
    conn.execute("DELETE FROM bom_names")
    conn.executemany(
        "INSERT INTO bom_names (name, tier, meaning, reference, strongs, proposals, sources, forms, people, notes, "
        "related, kind, volume) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [row for volume_rows in rows.values() for row in volume_rows],
    )
    conn.commit()
    return {slug: Counter(r[1] or "not yet researched" for r in volume_rows) for slug, volume_rows in rows.items()}


def main() -> None:
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB_PATH
    conn = connect(db_path)
    counts = build(conn)
    compact(conn)
    conn.close()
    for slug, volume_counts in counts.items():
        print(f"{slug}: wrote {sum(volume_counts.values())} names to {db_path}: {dict(volume_counts)}")


if __name__ == "__main__":
    main()
