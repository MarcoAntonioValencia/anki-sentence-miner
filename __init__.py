"""
Anki Sentence Miner — AI-Powered Sentence Generation

This add-on uses Gemini AI to generate natural, conversational sentences
from words in your vocabulary deck. It creates two types of cards:

1. Cloze Recall — Known words are hidden so you recall them in context
2. New Word Introduction — Sentences that introduce unfamiliar words

Install: Place this folder inside Anki's addons21 directory.
"""

from aqt import mw, gui_hooks
from aqt.utils import qconnect
from aqt.qt import QAction, QMenu


def _open_generator():
    """Open the main sentence generator dialog."""
    from .ui import GeneratorDialog
    dlg = GeneratorDialog(mw)
    dlg.exec()


def _open_api_key_setup():
    """Open the API key setup dialog."""
    from .ui import ApiKeyDialog
    dlg = ApiKeyDialog(mw)
    dlg.exec()


def _check_first_run():
    """Show API key wizard on first run if no key is configured."""
    try:
        config = mw.addonManager.getConfig(__name__)
        if config and not config.get("gemini_api_key"):
            from .ui import ApiKeyDialog
            from aqt import mw
            dlg = ApiKeyDialog(mw)
            dlg.exec()
    except Exception as e:
        print(f"Sentence Miner startup check failed: {e}")


def _setup_menu():
    """Add Sentence Miner menu items to the Tools menu."""
    # Create a submenu
    menu = QMenu("Sentence Miner", mw)

    # Generate sentences action
    generate_action = QAction("⚡ Generate Sentences...", mw)
    qconnect(generate_action.triggered, _open_generator)
    menu.addAction(generate_action)

    # API key setup action
    api_key_action = QAction("🔑 API Key Setup...", mw)
    qconnect(api_key_action.triggered, _open_api_key_setup)
    menu.addAction(api_key_action)

    # Add to Tools menu
    mw.form.menuTools.addMenu(menu)


# Register the menu when Anki's main window is ready
gui_hooks.main_window_did_init.append(_setup_menu)
gui_hooks.main_window_did_init.append(_check_first_run)
