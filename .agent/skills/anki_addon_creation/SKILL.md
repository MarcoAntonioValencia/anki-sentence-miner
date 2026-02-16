---
name: anki_addon_creation
description: A skill to create Anki add-ons based on official documentation.
---

# Anki Add-on Creation Skill

This skill provides a structured approach to developing Anki add-ons using Python and the `aqt` (Anki Qt) library.

## 1. Development Environment Setup

To get full type completion and access to Anki's libraries:

- **Install `aqt`**:
  ```bash
  pip install aqt[qt6]
  ```
- **Recommended IDE**: PyCharm or VS Code with Python extension.
- **Python Version**: Must match the version supported by your Anki version (usually 64-bit Python 3.9+).

## 2. Directory Structure

Add-ons are located in Anki's `addons21` folder. A basic add-on should have:

```text
my_addon_folder/
├── __init__.py      # Entry point for Anki
├── manifest.json    # (Optional) Metadata for AnkiWeb
└── web/             # (Optional) Static assets (JS, CSS, images)
```

## 3. Basic Add-on Example

Create a simple "Hello World" that adds a tool menu item:

```python
from aqt import mw
from aqt.utils import showInfo, qconnect
from aqt.qt import QAction

def testFunction() -> None:
    # Get card count from collection
    cardCount = mw.col.card_count()
    showInfo(f"Total cards in collection: {cardCount}")

# Create menu action
action = QAction("Show Card Count", mw)
qconnect(action.triggered, testFunction)

# Add to Tools menu
mw.form.menuTools.addAction(action)
```

## 4. Hooks and Filters

Anki uses a hook system to allow add-ons to respond to events.

### New Style Hooks (Recommended)
```python
from aqt import gui_hooks

def on_reviewer_did_show_question(card):
    print(f"Question shown for card: {card.id}")

gui_hooks.reviewer_did_show_question.append(on_reviewer_did_show_question)
```

### Notable Hooks
- `gui_hooks.reviewer_did_show_question`: Runs when a question is displayed.
- `gui_hooks.webview_will_set_content`: Modify HTML/CSS/JS before it's sent to a webview.
- `gui_hooks.webview_did_receive_js_message`: Handle messages sent from JS via `pycmd()`.

## 5. Webview Customization

To inject custom JS/CSS into Anki's webviews (Reviewer, Editor, etc.):

1. **Register Web Exports**:
   ```python
   from aqt import mw
   mw.addonManager.setWebExports(__name__, r"web/.*(css|js)")
   ```

2. **Inject into Webview**:
   ```python
   def on_webview_will_set_content(web_content, context):
       addon_package = mw.addonManager.addonFromModule(__name__)
       web_content.css.append(f"/_addons/{addon_package}/web/style.css")
       web_content.js.append(f"/_addons/{addon_package}/web/script.js")

   gui_hooks.webview_will_set_content.append(on_webview_will_set_content)
   ```

## 6. Official Resources
- [Official Documentation](https://addon-docs.ankiweb.net/intro.html)
- [Anki Source Code (GitHub)](https://github.com/ankitects/anki)
- [Add-on Demos](https://github.com/ankitects/anki-addons/tree/master/demos)
