"""
Sentence Generator - Core AI logic for generating sentences using Gemini API.

Queries Anki's collection for known/new words and builds prompts for
natural sentence generation with configurable known-word ratios.
"""

import json
import random
import subprocess
import sys
from typing import Optional

from aqt import mw
from aqt.utils import showWarning


def _ensure_google_genai():
    """Install google-generativeai if not already available."""
    try:
        import google.generativeai  # noqa: F401
    except ImportError:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "google-generativeai"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def get_known_words(deck_name: str, min_interval: int) -> list[str]:
    """
    Get words from the source deck that the user 'knows'
    (cards with interval >= min_interval days).

    Returns a list of the front field text for each qualifying card.
    """
    col = mw.col
    if col is None:
        return []

    # Search for cards in the deck with interval >= threshold
    query = f'"deck:{deck_name}" prop:ivl>={min_interval}'
    card_ids = col.find_cards(query)

    words = []
    seen = set()
    for card_id in card_ids:
        card = col.get_card(card_id)
        note = card.note()
        # Use the first field as the "word"
        if note.fields and note.fields[0]:
            word = note.fields[0].strip()
            # Strip any HTML tags
            word = col.media.strip(word) if hasattr(col.media, 'strip') else word
            if word and word not in seen:
                words.append(word)
                seen.add(word)

    return words


def get_new_words(deck_name: str, max_interval: int) -> list[str]:
    """
    Get words from the source deck that are new or weak
    (cards with interval < max_interval days, including new cards).

    Returns a list of the front field text for each qualifying card.
    """
    col = mw.col
    if col is None:
        return []

    # Get new cards (never reviewed) and cards with low interval
    query_new = f'"deck:{deck_name}" is:new'
    query_young = f'"deck:{deck_name}" prop:ivl<{max_interval} -is:new'

    card_ids = list(col.find_cards(query_new)) + list(col.find_cards(query_young))

    words = []
    seen = set()
    for card_id in card_ids:
        card = col.get_card(card_id)
        note = card.note()
        if note.fields and note.fields[0]:
            word = note.fields[0].strip()
            word = col.media.strip(word) if hasattr(col.media, 'strip') else word
            if word and word not in seen:
                words.append(word)
                seen.add(word)

    return words


def build_prompt(
    known_words: list[str],
    new_words: list[str],
    target_language: str,
    native_language: str,
    known_pct: int,
    cloze_pct: int,
    count: int,
) -> str:
    """
    Build the Gemini prompt requesting natural sentences.

    Args:
        known_words: Words the user knows well
        new_words: Words to potentially introduce
        target_language: Language being learned
        native_language: User's native language for translations
        known_pct: Percentage of words in each sentence that should be known
        cloze_pct: Percentage of sentences that should be cloze type
        count: Total number of sentences to generate
    """
    cloze_count = max(1, round(count * cloze_pct / 100))
    new_word_count = count - cloze_count

    # Sample words to keep the prompt manageable
    sampled_known = random.sample(known_words, min(len(known_words), 50))
    sampled_new = random.sample(new_words, min(len(new_words), 20)) if new_words else []

    prompt = f"""You are a {target_language} language tutor creating practice sentences for a student.

The student KNOWS these {target_language} words well:
{json.dumps(sampled_known, ensure_ascii=False)}

The student is LEARNING (or doesn't yet know) these {target_language} words:
{json.dumps(sampled_new, ensure_ascii=False)}

Generate exactly {count} sentences in {target_language}. Each sentence must:
- Sound completely natural — something a native {target_language} speaker would actually say in daily conversation
- NOT be awkward, unnatural, or a forced combination of random words
- Be appropriate in difficulty for a language learner

SENTENCE TYPES:
1. CLOZE sentences ({cloze_count} sentences): Use ONLY known words. These sentences test recall of words the student already knows. Pick 1-2 known words per sentence that should be hidden (the student will guess them from context). Mark these words with double brackets like [[word]].

2. NEW WORD sentences ({new_word_count} sentences): Introduce 1-2 new/learning words alongside known words. About {known_pct}% of content words should be from the known list. Bold the new words with **word**.

Respond ONLY with a JSON array. Each element must have:
- "sentence": the {target_language} sentence (with [[word]] for cloze or **word** for new)
- "translation": natural {native_language} translation
- "type": "cloze" or "new_word"
- "hidden_words": (cloze only) array of objects with "word" and "reading" (pronunciation/transliteration if applicable, else empty string)
- "new_words": (new_word only) array of objects with "word", "reading", and "meaning" ({native_language} definition)

Example response format:
[
  {{
    "sentence": "...",
    "translation": "...",
    "type": "cloze",
    "hidden_words": [{{"word": "...", "reading": "..."}}],
    "new_words": []
  }},
  {{
    "sentence": "...",
    "translation": "...",
    "type": "new_word",
    "hidden_words": [],
    "new_words": [{{"word": "...", "reading": "...", "meaning": "..."}}]
  }}
]

Return ONLY the JSON array, no other text."""

    return prompt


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
