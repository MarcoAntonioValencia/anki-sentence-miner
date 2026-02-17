"""
Note Manager - Handles deck creation, note type setup, and adding generated
sentence notes to the Anki collection.
"""

import re
from typing import Optional

from anki.models import NotetypeDict
from aqt import mw
from aqt.utils import showWarning


BASIC_NOTE_TYPE_NAME = "AI Sentence"
CLOZE_NOTE_TYPE_NAME = "AI Sentence Cloze"

# ── Card templates ──────────────────────────────────────────────────────────

BASIC_FRONT_TEMPLATE = """\
<div class="sentence">{{Sentence}}</div>
<div class="hint">{{hint:NewWords}}</div>
"""

BASIC_BACK_TEMPLATE = """\
<div class="sentence">{{Sentence}}</div>
<hr id="answer">
<div class="translation">{{Translation}}</div>
<div class="new-words">{{NewWords}}</div>
{{#Notes}}<div class="notes">{{Notes}}</div>{{/Notes}}
"""

CLOZE_FRONT_TEMPLATE = """\
<div class="sentence">{{cloze:Text}}</div>
"""

CLOZE_BACK_TEMPLATE = """\
<div class="sentence">{{cloze:Text}}</div>
<hr id="answer">
<div class="translation">{{Translation}}</div>
{{#Notes}}<div class="notes">{{Notes}}</div>{{/Notes}}
"""

CARD_CSS = """\
.card {
    font-family: "Noto Sans", "Noto Sans JP", "Noto Sans CJK", Arial, sans-serif;
    font-size: 22px;
    text-align: center;
    color: #2d2d2d;
    background-color: #fafafa;
    padding: 20px;
    line-height: 1.6;
}

.sentence {
    font-size: 26px;
    margin-bottom: 15px;
    font-weight: 500;
}

.sentence b {
    color: #e65100;
    border-bottom: 2px solid #e65100;
}

.translation {
    font-size: 18px;
    color: #555;
    margin: 10px 0;
    font-style: italic;
}

.new-words {
    font-size: 16px;
    color: #1565c0;
    margin: 10px 0;
    text-align: left;
    display: inline-block;
}

.notes {
    font-size: 14px;
    color: #777;
    margin-top: 10px;
}

.hint a {
    color: #999;
    font-size: 14px;
}

.cloze {
    font-weight: bold;
    color: #1565c0;
}

hr#answer {
    border: none;
    border-top: 1px solid #ddd;
    margin: 15px 0;
}

.nightMode .card {
    color: #e0e0e0;
    background-color: #1e1e1e;
}

.nightMode .translation { color: #aaa; }
.nightMode .new-words { color: #64b5f6; }
.nightMode .notes { color: #888; }
.nightMode .sentence b { color: #ff8a65; border-color: #ff8a65; }
.nightMode .cloze { color: #64b5f6; }
.nightMode hr#answer { border-color: #444; }
"""


def ensure_deck_exists(deck_name: str) -> int:
    """Create the target deck if it doesn't exist. Returns the deck ID."""
    col = mw.col
    deck_id = col.decks.id(deck_name, create=True)
    return deck_id


def _get_or_create_basic_note_type() -> NotetypeDict:
    """Get or create the Basic 'AI Sentence' note type."""
    col = mw.col
    model = col.models.by_name(BASIC_NOTE_TYPE_NAME)
    if model:
        return model

    model = col.models.new(BASIC_NOTE_TYPE_NAME)

    # Add fields
    for field_name in ["Sentence", "Translation", "NewWords", "Notes"]:
        field = col.models.new_field(field_name)
        col.models.add_field(model, field)

    # Add card template
    template = col.models.new_template("Card 1")
    template["qfmt"] = BASIC_FRONT_TEMPLATE
    template["afmt"] = BASIC_BACK_TEMPLATE
    col.models.add_template(model, template)

    model["css"] = CARD_CSS

    col.models.add(model)
    return model


def _get_or_create_cloze_note_type() -> NotetypeDict:
    """Get or create the Cloze 'AI Sentence Cloze' note type."""
    col = mw.col
    model = col.models.by_name(CLOZE_NOTE_TYPE_NAME)
    if model:
        return model

    model = col.models.new(CLOZE_NOTE_TYPE_NAME)
    model["type"] = 1  # Cloze type

    # Add fields
    for field_name in ["Text", "Translation", "Notes"]:
        field = col.models.new_field(field_name)
        col.models.add_field(model, field)

    # Add cloze template
    template = col.models.new_template("Cloze")
    template["qfmt"] = CLOZE_FRONT_TEMPLATE
    template["afmt"] = CLOZE_BACK_TEMPLATE
    col.models.add_template(model, template)

    model["css"] = CARD_CSS

    col.models.add(model)
    return model


def ensure_note_types_exist() -> tuple[NotetypeDict, NotetypeDict]:
    """Ensure both note types exist. Returns (basic_model, cloze_model)."""
    basic = _get_or_create_basic_note_type()
    cloze = _get_or_create_cloze_note_type()
    return basic, cloze


def _convert_cloze_markers(sentence: str) -> str:
    """
    Convert [[word]] markers to Anki cloze syntax {{c1::word}}.
    Each hidden word gets a separate cloze number.
    """
    counter = [0]

    def replace_match(m):
        counter[0] += 1
        return "{{" + f"c{counter[0]}::{m.group(1)}" + "}}"

    return re.sub(r"\[\[(.+?)\]\]", replace_match, sentence)


# ── Sentence Deduplication Helpers ──────────────────────────────────────────

_HTML_STRIP_RE = re.compile(r"<[^>]+>")
_CLOZE_STRIP_RE = re.compile(r"\{\{c\d+::(.*?)(::.*?)?\}\}")

def normalize_sentence(text: str) -> str:
    """
    Normalize sentence for comparison:
    1. Strip HTML tags
    2. Strip cloze syntax {{c1::word::hint}} -> word
    3. Lowercase and strip whitespace
    """
    # Strip HTML
    text = _HTML_STRIP_RE.sub("", text)
    # Strip cloze markers, keeping the content
    text = _CLOZE_STRIP_RE.sub(r"\1", text)
    # Strip double brackets [[word]] -> word (from Gemini output)
    text = text.replace("[[", "").replace("]]", "")
    # Strip bold markers **word** -> word
    text = text.replace("**", "")

    return text.strip().lower()


def get_existing_sentences(deck_name: str) -> set[str]:
    """
    Get a set of all normalized sentences currently in the output deck.
    Used for deduplication.
    """
    col = mw.col
    if col is None:
        return set()

    # Find all notes in the deck
    # We look for notes that have the fields we use
    query = f'"deck:{deck_name}"'
    card_ids = col.find_cards(query)

    seen_sentences = set()
    seen_nids = set()

    for cid in card_ids:
        card = col.get_card(cid)
        if card.nid in seen_nids:
            continue
        seen_nids.add(card.nid)

        note = card.note()
        if not note.fields:
            continue

        # Check for field 0 (Sentence/Text)
        if len(note.fields) > 0 and note.fields[0]:
            normalized = normalize_sentence(note.fields[0])
            if normalized:
                seen_sentences.add(normalized)

    return seen_sentences


# ── Note Addition ───────────────────────────────────────────────────────────

def add_basic_note(
    deck_name: str,
    sentence_data: dict,
    reading_mode: str = "hint",
) -> Optional[int]:
    """
    Add a new-word introduction note (Basic type).

    reading_mode controls how pronunciation/readings are shown:
        - "hint": reading shown in parentheses next to the word
        - "definition": reading appended to the meaning line
        - "none": readings are omitted
    """
    col = mw.col
    model = col.models.by_name(BASIC_NOTE_TYPE_NAME)
    if not model:
        showWarning(f"Note type '{BASIC_NOTE_TYPE_NAME}' not found.")
        return None

    deck_id = ensure_deck_exists(deck_name)

    note = col.new_note(model)

    # Convert **word** to <b>word</b> for HTML rendering
    sentence_html = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", sentence_data["sentence"])
    note.fields[0] = sentence_html  # Sentence
    note.fields[1] = sentence_data.get("translation", "")  # Translation

    # Format new words based on reading_mode
    new_words_parts = []
    for w in sentence_data.get("new_words", []):
        reading = w.get("reading", "")
        meaning = w.get("meaning", "")

        if reading_mode == "hint" and reading:
            # Reading in parentheses, meaning after dash
            entry = f"<b>{w['word']}</b> ({reading})"
            if meaning:
                entry += f" — {meaning}"
        elif reading_mode == "definition" and reading:
            # Reading combined with meaning
            if meaning:
                entry = f"<b>{w['word']}</b> — {meaning} [{reading}]"
            else:
                entry = f"<b>{w['word']}</b> [{reading}]"
        else:
            # No reading shown
            entry = f"<b>{w['word']}</b>"
            if meaning:
                entry += f" — {meaning}"

        new_words_parts.append(entry)
    note.fields[2] = "<br>".join(new_words_parts)  # NewWords

    # Build Notes field
    existing_notes = sentence_data.get("notes", "")
    breakdown = sentence_data.get("breakdown", "")
    
    if breakdown:
        if existing_notes:
            note.fields[3] = f"{existing_notes}<br><br><b>Grammar Breakdown:</b><br>{breakdown}"
        else:
            note.fields[3] = f"<b>Grammar Breakdown:</b><br>{breakdown}"
    else:
        note.fields[3] = existing_notes  # Notes

    note.model()["did"] = deck_id
    col.add_note(note, deck_id)

    return note.id


def add_cloze_note(
    deck_name: str,
    sentence_data: dict,
    reading_mode: str = "hint",
) -> Optional[int]:
    """
    Add a cloze recall note.

    reading_mode controls how pronunciation/readings are shown:
        - "hint": reading shown as cloze hint {{c1::word::reading}}
        - "definition": reading added to the Notes field
        - "none": readings are omitted
    """
    col = mw.col
    model = col.models.by_name(CLOZE_NOTE_TYPE_NAME)
    if not model:
        showWarning(f"Note type '{CLOZE_NOTE_TYPE_NAME}' not found.")
        return None

    deck_id = ensure_deck_exists(deck_name)

    note = col.new_note(model)

    # Convert [[word]] to {{c1::word}} syntax
    cloze_text = _convert_cloze_markers(sentence_data["sentence"])

    # Handle reading based on mode
    reading_notes = []
    for hw in sentence_data.get("hidden_words", []):
        reading = hw.get("reading", "")
        if not reading:
            continue

        word = hw["word"]

        if reading_mode == "hint":
            # Reading as cloze hint: {{c1::word::reading}}
            cloze_text = cloze_text.replace(
                f"::{word}" + "}}",
                f"::{word}::{reading}" + "}}",
            )
        elif reading_mode == "definition":
            # Collect readings to add to the Notes field
            reading_notes.append(f"{word} [{reading}]")
        # "none" → do nothing

    note.fields[0] = cloze_text  # Text
    note.fields[1] = sentence_data.get("translation", "")  # Translation

    # Build Notes field
    existing_notes = sentence_data.get("notes", "")
    breakdown = sentence_data.get("breakdown", "")
    
    final_notes_parts = []
    if existing_notes:
        final_notes_parts.append(existing_notes)
    if reading_notes:
        final_notes_parts.append("Readings: " + ", ".join(reading_notes))
    if breakdown:
        final_notes_parts.append(f"<b>Grammar Breakdown:</b><br>{breakdown}")
        
    note.fields[2] = "<br><br>".join(final_notes_parts)

    note.model()["did"] = deck_id
    col.add_note(note, deck_id)

    return note.id
