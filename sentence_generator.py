"""
Sentence Generator - Core AI logic for generating sentences using Gemini API.

Queries Anki's collection for known/new words and builds prompts for
natural sentence generation with configurable known-word ratios.

Optimizations:
- Fast word retrieval via note-level deduplication
- In-memory word list cache with TTL
- Smart sampling by tags/topic for coherent sentences
- Priority weighting for new words (lapses, ease, recency)
"""

import json
import random
import re
import subprocess
import sys
import time
from collections import defaultdict
from typing import Optional

from aqt import mw
from aqt.utils import showWarning


# ═══════════════════════════════════════════════════════════════════════════
# Word List Cache
# ═══════════════════════════════════════════════════════════════════════════

_word_cache: dict[str, dict] = {}
_CACHE_TTL_SECONDS = 300  # 5 minutes


def _cache_key(deck_name: str, min_interval: int) -> str:
    return f"{deck_name}|{min_interval}"


def invalidate_cache():
    """Clear the entire word cache (e.g., after deck modifications)."""
    _word_cache.clear()


def _get_cached(key: str) -> Optional[dict]:
    """Return cached entry if still valid, else None."""
    entry = _word_cache.get(key)
    if entry and (time.time() - entry["timestamp"]) < _CACHE_TTL_SECONDS:
        return entry
    elif entry:
        del _word_cache[key]
    return None


# ═══════════════════════════════════════════════════════════════════════════
# Dependency Management
# ═══════════════════════════════════════════════════════════════════════════

def _ensure_google_genai():
    """Install google-generativeai if not already available."""
    try:
        import google.generativeai  # noqa: F401
    except ImportError:
        # Detect critical Anki dependency versions to prevent downgrades
        import importlib.metadata
        try:
            pb_ver = importlib.metadata.version("protobuf")
        except importlib.metadata.PackageNotFoundError:
            pb_ver = "6.31.1"  # Fallback to known safe version for this Anki build
        
        try:
            te_ver = importlib.metadata.version("typing-extensions")
        except importlib.metadata.PackageNotFoundError:
            te_ver = "4.14.0"

        # Force pip to respect Anki's versions during installation
        subprocess.check_call(
            [
                sys.executable, "-m", "pip", "install", 
                "google-generativeai",
                f"protobuf=={pb_ver}",
                f"typing-extensions=={te_ver}"
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


# ═══════════════════════════════════════════════════════════════════════════
# HTML Stripping Utility
# ═══════════════════════════════════════════════════════════════════════════

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SOUND_RE = re.compile(r"\[sound:[^\]]+\]")
_IMG_RE = re.compile(r"<img[^>]*>")


def _strip_html(text: str) -> str:
    """Remove HTML tags, sound refs, and image refs from field text."""
    text = _IMG_RE.sub("", text)
    text = _SOUND_RE.sub("", text)
    text = _HTML_TAG_RE.sub("", text)
    return text.strip()


# ═══════════════════════════════════════════════════════════════════════════
# Word Retrieval (Optimized)
# ═══════════════════════════════════════════════════════════════════════════

def _fetch_word_data(deck_name: str, min_interval: int) -> dict:
    """
    Fetch all word data from a deck in a single pass.

    Returns a dict with:
      - "known_words": list of {"word": str, "tags": list[str]}
      - "new_words":   list of {"word": str, "tags": list[str],
                                 "priority": float}  (higher = needs more work)
      - "timestamp": float

    Optimization: collects card IDs, deduplicates by note ID, and fetches
    each note only once instead of per-card.
    """
    col = mw.col
    if col is None:
        return {"known_words": [], "new_words": [], "timestamp": time.time()}

    # ── 1. Gather all card IDs in one pass ──────────────────────────────
    known_card_ids = col.find_cards(
        f'"deck:{deck_name}" prop:ivl>={min_interval}'
    )
    new_card_ids = list(col.find_cards(f'"deck:{deck_name}" is:new'))
    young_card_ids = list(col.find_cards(
        f'"deck:{deck_name}" prop:ivl<{min_interval} -is:new'
    ))
    weak_card_ids = new_card_ids + young_card_ids

    # ── 2. Build note_id → card metadata maps (deduplicate by note) ─────
    known_note_ids: set[int] = set()
    for cid in known_card_ids:
        card = col.get_card(cid)
        known_note_ids.add(card.nid)

    # For new/weak cards, collect priority signals per note
    weak_note_data: dict[int, dict] = {}  # nid → {lapses, ease, last_review}
    for cid in weak_card_ids:
        card = col.get_card(cid)
        nid = card.nid
        if nid in known_note_ids:
            continue  # skip if note already "known" via another card
        if nid not in weak_note_data:
            weak_note_data[nid] = {
                "lapses": card.lapses,
                "ease": card.factor / 1000.0 if card.factor else 2.5,
                "ivl": card.ivl,
                "queue": card.queue,
            }
        else:
            # Take the worst stats across cards of the same note
            existing = weak_note_data[nid]
            existing["lapses"] = max(existing["lapses"], card.lapses)
            existing["ease"] = min(existing["ease"], card.factor / 1000.0 if card.factor else 2.5)

    # ── 3. Fetch notes and extract words ────────────────────────────────
    known_words = []
    seen_words: set[str] = set()

    for nid in known_note_ids:
        note = col.get_note(nid)
        if note.fields and note.fields[0]:
            word = _strip_html(note.fields[0])
            if word and word not in seen_words:
                known_words.append({
                    "word": word,
                    "tags": list(note.tags),
                })
                seen_words.add(word)

    new_words = []
    for nid, card_data in weak_note_data.items():
        note = col.get_note(nid)
        if note.fields and note.fields[0]:
            word = _strip_html(note.fields[0])
            if word and word not in seen_words:
                # Priority score: higher = needs more reinforcement
                # Factors: more lapses → higher, lower ease → higher,
                #          new cards (queue=0) → high priority
                priority = (
                    card_data["lapses"] * 2.0
                    + (3.0 - card_data["ease"])
                    + (3.0 if card_data["queue"] == 0 else 0.0)
                )
                new_words.append({
                    "word": word,
                    "tags": list(note.tags),
                    "priority": priority,
                })
                seen_words.add(word)

    return {
        "known_words": known_words,
        "new_words": new_words,
        "timestamp": time.time(),
    }


def get_known_words(deck_name: str, min_interval: int) -> list[str]:
    """
    Get words the user knows (interval >= threshold).
    Uses cache if available.
    """
    key = _cache_key(deck_name, min_interval)
    cached = _get_cached(key)
    if not cached:
        cached = _fetch_word_data(deck_name, min_interval)
        _word_cache[key] = cached
    return [w["word"] for w in cached["known_words"]]


def get_new_words(deck_name: str, min_interval: int) -> list[str]:
    """
    Get new/weak words (interval < threshold or unseen).
    Uses cache if available.
    """
    key = _cache_key(deck_name, min_interval)
    cached = _get_cached(key)
    if not cached:
        cached = _fetch_word_data(deck_name, min_interval)
        _word_cache[key] = cached
    return [w["word"] for w in cached["new_words"]]


# ═══════════════════════════════════════════════════════════════════════════
# Smart Word Sampling
# ═══════════════════════════════════════════════════════════════════════════

def _group_by_tags(word_entries: list[dict]) -> dict[str, list[dict]]:
    """
    Group word entries by their tags.
    Words with no tags go into a "_untagged" group.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    for entry in word_entries:
        if entry["tags"]:
            for tag in entry["tags"]:
                groups[tag].append(entry)
        else:
            groups["_untagged"].append(entry)
    return dict(groups)


def _sample_known_smart(
    deck_name: str,
    min_interval: int,
    count: int = 50,
) -> list[str]:
    """
    Smart sampling of known words. Tries to pick thematically related
    words when tags are available, falling back to random sampling.

    Strategy:
    1. Group words by tags
    2. Pick 1-2 dominant tag groups
    3. Fill from those groups first, then pad with random others
    """
    key = _cache_key(deck_name, min_interval)
    cached = _get_cached(key)
    if not cached:
        cached = _fetch_word_data(deck_name, min_interval)
        _word_cache[key] = cached

    known_entries = cached["known_words"]
    if len(known_entries) <= count:
        return [w["word"] for w in known_entries]

    groups = _group_by_tags(known_entries)

    # If no meaningful tags, fall back to random
    meaningful_groups = {k: v for k, v in groups.items() if k != "_untagged"}
    if not meaningful_groups:
        sampled = random.sample(known_entries, count)
        return [w["word"] for w in sampled]

    # Pick 1-2 tag groups with the most words
    sorted_groups = sorted(meaningful_groups.items(), key=lambda x: -len(x[1]))
    num_focus_groups = min(2, len(sorted_groups))
    focus_groups = sorted_groups[:num_focus_groups]

    # Take ~70% from focus groups, ~30% from everything else
    focus_count = int(count * 0.7)
    other_count = count - focus_count

    # Collect focus words (deduplicated)
    focus_words: list[dict] = []
    focus_seen: set[str] = set()
    for _, entries in focus_groups:
        for entry in entries:
            if entry["word"] not in focus_seen:
                focus_words.append(entry)
                focus_seen.add(entry["word"])

    sampled_focus = random.sample(focus_words, min(len(focus_words), focus_count))

    # Collect "other" words not in focus
    other_words = [e for e in known_entries if e["word"] not in focus_seen]
    sampled_other = random.sample(other_words, min(len(other_words), other_count))

    result = sampled_focus + sampled_other
    return [w["word"] for w in result]


def _sample_new_prioritized(
    deck_name: str,
    min_interval: int,
    count: int = 20,
) -> list[dict]:
    """
    Priority-weighted sampling of new words.
    Words with more lapses, lower ease, or that are brand new
    get picked first  — they need the most reinforcement.

    Returns list of {"word", "tags", "priority"} dicts.
    """
    key = _cache_key(deck_name, min_interval)
    cached = _get_cached(key)
    if not cached:
        cached = _fetch_word_data(deck_name, min_interval)
        _word_cache[key] = cached

    new_entries = cached["new_words"]
    if len(new_entries) <= count:
        return new_entries

    # Sort by priority descending, then take top N with some randomness
    # Add slight jitter so it's not always the exact same top words
    for entry in new_entries:
        entry["_sort_key"] = entry["priority"] + random.uniform(0, 1.0)

    sorted_entries = sorted(new_entries, key=lambda x: -x["_sort_key"])

    # Take the top ~150%, then randomly sample from that pool
    # This keeps high-priority words likely while adding variety
    pool_size = min(len(sorted_entries), count * 2)
    pool = sorted_entries[:pool_size]
    sampled = random.sample(pool, min(len(pool), count))

    # Clean up temp key
    for entry in new_entries:
        entry.pop("_sort_key", None)

    return sampled


# ═══════════════════════════════════════════════════════════════════════════
# Prompt Building
# ═══════════════════════════════════════════════════════════════════════════

def build_prompt(
    known_words: list[str],
    new_words: list[str],
    target_language: str,
    native_language: str,
    known_pct: int,
    cloze_pct: int,
    count: int,
    deck_name: str = "",
    min_interval: int = 7,
    include_breakdown: bool = True,
) -> str:
    """
    Build the Gemini prompt requesting natural sentences.

    Uses smart sampling (tag-aware for known, priority-weighted for new)
    instead of naive random sampling.
    """
    cloze_count = max(1, round(count * cloze_pct / 100))
    new_word_count = count - cloze_count

    # Smart sampling
    if deck_name:
        sampled_known = _sample_known_smart(deck_name, min_interval, count=50)
        sampled_new_entries = _sample_new_prioritized(deck_name, min_interval, count=20)
        sampled_new = [e["word"] for e in sampled_new_entries]
    else:
        # Fallback: plain random sampling from pre-fetched lists
        sampled_known = random.sample(known_words, min(len(known_words), 50))
        sampled_new = random.sample(new_words, min(len(new_words), 20)) if new_words else []

    prompt = f"""You are a {target_language} language tutor creating practice sentences for a student.

The student KNOWS these {target_language} words well:
{json.dumps(sampled_known, ensure_ascii=False)}

The student is LEARNING (or doesn't yet know) these {target_language} words:
{json.dumps(sampled_new, ensure_ascii=False)}

IMPORTANT INSTRUCTION ON GRAMMAR:
The provided words are lemmas (dictionary forms). You MUST conjugate or inflect them as necessary to fit the grammar of the sentence (e.g. change tense, pluralize, adjust for gender/case).
- Do NOT force the word to appear exactly as listed if it would be grammatically incorrect or awkward.
- If a word is a verb, use the appropriate tense/conjugation for the context.
- If a word is a noun/adjective, allow for pluralization or case changes.

Generate exactly {count} sentences in {target_language}. Each sentence must:
- Sound completely natural — something a native {target_language} speaker would actually say in daily conversation
- NOT be awkward, unnatural, or a forced combination of random words
- Be appropriate in difficulty for a language learner

SENTENCE TYPES:
1. CLOZE sentences ({cloze_count} sentences): Use ONLY known words. These sentences test recall of words the student already knows. Pick 1-2 known words per sentence that should be hidden (the student will guess them from context). Mark these words with double brackets like [[word]]. Note: the hidden word inside brackets should be the CONJUGATED form used in the sentence.

2. NEW WORD sentences ({new_word_count} sentences): Introduce 1-2 new/learning words alongside known words. About {known_pct}% of content words should be from the known list. Bold the new words with **word** (bold the CONJUGATED form).

Respond ONLY with a JSON array. Each element must have:
- "sentence": the {target_language} sentence (with [[word]] for cloze or **word** for new)
- "translation": natural {native_language} translation
- "type": "cloze" or "new_word"
- "hidden_words": (cloze only) array of objects with "word" (the EXACT string inside brackets) and "reading" (pronunciation/transliteration of that form)
- "new_words": (new_word only) array of objects with "word" (the LEMMA/dictionary form), "reading" (pronunciation of lemma), and "meaning" ({native_language} definition of lemma)
- "breakdown": (optional) If requested, a detailed string providing a word-by-word analysis of grammar, particles, and composition (similar to: "word (pronunciation): Meaning [Grammar note]"). Use Markdown for formatting.


Example response format:
[
  {{
    "sentence": "I became [[interested]] in music.",
    "translation": "...",
    "type": "cloze",
    "hidden_words": [{{"word": "interested", "reading": "..."}}],
    "new_words": []
  }},
  {{
    "sentence": "She **bought** a new car.",
    "translation": "...",
    "type": "new_word",
    "hidden_words": [],
    "new_words": [{{"word": "buy", "reading": "...", "meaning": "to purchase"}}]
  }}
]

Return ONLY the JSON array, no other text."""

    if include_breakdown:
        breakdown_instruction = f"""
        ADDITIONAL INSTRUCTION:
        Include a "breakdown" field for EVERY sentence. 
        The breakdown should be a clear, word-by-word analysis of the {target_language} sentence, explaining each component, any particles (like subject/object markers), and how the grammar works. 
        Format it like this:
        word (reading): meaning (brief grammar note)
        
        Example for 어제 집에서 라면을 먹었어요:
        어제 (eo-je): Yesterday (Time word)
        집에서 (jib-e-seo): At home (집 = home + 에서 = location particle)
        ... etc.
        """
        prompt = prompt.replace("Respond ONLY with a JSON array.", breakdown_instruction + "\nRespond ONLY with a JSON array.")

    return prompt


# ═══════════════════════════════════════════════════════════════════════════
# Gemini API Call
# ═══════════════════════════════════════════════════════════════════════════

def generate_sentences(
    api_key: str,
    model_name: str,
    prompt: str,
) -> Optional[list[dict]]:
    """
    Call the Gemini API to generate sentences.

    Returns a list of sentence dictionaries, or None on error.
    """
    _ensure_google_genai()

    try:
        import google.generativeai as genai

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(model_name)

        response = model.generate_content(
            prompt,
            generation_config=genai.types.GenerationConfig(
                temperature=0.9,
                top_p=0.95,
                response_mime_type="application/json",
            ),
        )

        # Parse the JSON response
        text = response.text.strip()

        # Handle possible markdown code block wrapping
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1])

        sentences = json.loads(text)

        if not isinstance(sentences, list):
            showWarning("Gemini returned an unexpected format. Please try again.")
            return None

        return sentences

    except ImportError:
        showWarning(
            "Could not install google-generativeai package.\n"
            "Please install it manually: pip install google-generativeai"
        )
        return None
    except json.JSONDecodeError as e:
        showWarning(f"Failed to parse Gemini response as JSON:\n{e}")
        return None
    except Exception as e:
        showWarning(f"Error generating sentences:\n{e}")
        return None
