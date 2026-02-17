# Sentence Miner Configuration

## Getting Your Gemini API Key (Free)

1. Go to [Google AI Studio](https://aistudio.google.com/apikey)
2. Sign in with your Google account
3. Click **"Create API Key"**
4. Select any Google Cloud project (or create one — it's free)
5. Copy the generated key
6. Paste it into the `gemini_api_key` field below

> The free tier gives you plenty of requests per day for sentence generation.

## Settings

| Key | Default | Description |
|-----|---------|-------------|
| `gemini_api_key` | `""` | Your Gemini API key (required) |
| `target_language` | `""` | The language you are learning (e.g. "Japanese", "Spanish") |
| `native_language` | `""` | Your native language for translations (e.g. "English") |
| `source_deck` | `""` | Name of your vocabulary deck to pull words from |
| `sentence_deck` | `"AI Sentences"` | Name of the deck where generated sentences will go |
| `known_interval_days` | `7` | Minimum review interval (days) for a word to be "known" |
| `known_word_percentage` | `70` | Target % of known words in each generated sentence |
| `cloze_percentage` | `70` | % of generated cards that are Cloze (recall) type vs new-word introduction |
| `sentences_per_batch` | `5` | How many sentences to generate per run |
| `gemini_model` | `"gemini-flash-latest"` | Gemini model to use (free tier models: gemini-2.5-flash, gemini-2.5-flash-lite) |
| `include_breakdown` | `true` | Whether to include a word-by-word grammar breakdown in notes |
