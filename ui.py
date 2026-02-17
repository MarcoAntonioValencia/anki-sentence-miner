"""
UI Module - PyQt dialogs for the Sentence Miner add-on.

Provides:
- ApiKeyDialog: First-run wizard for Gemini API key setup
- GeneratorDialog: Main sentence generation interface
"""

from aqt.qt import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QComboBox,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QCheckBox,
    QProgressBar,
    QGroupBox,
    QFormLayout,
    QMessageBox,
    Qt,
    QFont,
    QThread,
    pyqtSignal,
)
from aqt import mw
from aqt.utils import showInfo, showWarning, tooltip

from . import sentence_generator
from . import note_manager

# Use __package__ for config access — __name__ resolves to "pkg.ui"
# but Anki's addonManager expects the package name only
ADDON_PACKAGE = __package__


# ═══════════════════════════════════════════════════════════════════════════
# API Key Setup Dialog
# ═══════════════════════════════════════════════════════════════════════════

class ApiKeyDialog(QDialog):
    """First-run wizard to help users set up their Gemini API key."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sentence Miner — API Key Setup")
        self.setMinimumWidth(520)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # Title
        title = QLabel("🔑 Set Up Your Gemini API Key")
        title_font = QFont()
        title_font.setPointSize(14)
        title_font.setBold(True)
        title.setFont(title_font)
        layout.addWidget(title)

        # Instructions
        instructions = QLabel(
            "<ol>"
            "<li>Go to <a href='https://aistudio.google.com/apikey'>"
            "Google AI Studio — API Keys</a></li>"
            "<li>Sign in with your Google account</li>"
            "<li>Click <b>\"Create API Key\"</b></li>"
            "<li>Select any Google Cloud project (or create one — it's free)</li>"
            "<li>Copy the generated key and paste it below</li>"
            "</ol>"
            "<p style='color: #666;'>The free tier gives you hundreds of requests "
            "per day — more than enough for sentence generation.</p>"
        )
        instructions.setOpenExternalLinks(True)
        instructions.setWordWrap(True)
        layout.addWidget(instructions)

        # API Key input
        key_group = QGroupBox("API Key")
        key_layout = QHBoxLayout()
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("Paste your Gemini API key here...")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        key_layout.addWidget(self.key_input)

        self.show_key_btn = QPushButton("👁")
        self.show_key_btn.setFixedWidth(35)
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.toggled.connect(self._toggle_key_visibility)
        key_layout.addWidget(self.show_key_btn)

        key_group.setLayout(key_layout)
        layout.addWidget(key_group)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.test_btn = QPushButton("Test Key")
        self.test_btn.clicked.connect(self._test_key)
        btn_layout.addWidget(self.test_btn)

        self.save_btn = QPushButton("Save")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save_key)
        btn_layout.addWidget(self.save_btn)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(cancel_btn)

        layout.addLayout(btn_layout)

        # Load existing key if present
        config = mw.addonManager.getConfig(ADDON_PACKAGE)
        if config and config.get("gemini_api_key"):
            self.key_input.setText(config["gemini_api_key"])

    def _toggle_key_visibility(self, checked):
        if checked:
            self.key_input.setEchoMode(QLineEdit.EchoMode.Normal)
        else:
            self.key_input.setEchoMode(QLineEdit.EchoMode.Password)

    def _test_key(self):
        key = self.key_input.text().strip()
        if not key:
            showWarning("Please enter an API key first.")
            return

        self.test_btn.setText("Testing...")
        self.test_btn.setEnabled(False)

        try:
            sentence_generator._ensure_google_genai()
            import google.generativeai as genai
            genai.configure(api_key=key)
            model = genai.GenerativeModel("gemini-2.5-flash")
            response = model.generate_content("Say 'API key works!' in exactly those words.")
            if response and response.text:
                showInfo("✅ API key is valid and working!")
            else:
                showWarning("API key may be invalid — no response received.")
        except Exception as e:
            showWarning(f"API key test failed:\n{e}")
        finally:
            self.test_btn.setText("Test Key")
            self.test_btn.setEnabled(True)

    def _save_key(self):
        key = self.key_input.text().strip()
        if not key:
            showWarning("Please enter an API key.")
            return

        config = mw.addonManager.getConfig(ADDON_PACKAGE) or {}
        config["gemini_api_key"] = key
        mw.addonManager.writeConfig(ADDON_PACKAGE, config)
        tooltip("API key saved!")
        self.accept()


# ═══════════════════════════════════════════════════════════════════════════
# Background Worker Thread
# ═══════════════════════════════════════════════════════════════════════════

class GeneratorThread(QThread):
    """Background thread for calling Gemini API without blocking the UI."""

    finished = pyqtSignal(object)  # list[dict] or None
    error = pyqtSignal(str)

    def __init__(self, api_key, model, prompt):
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.prompt = prompt

    def run(self):
        try:
            result = sentence_generator.generate_sentences(
                self.api_key, self.model, self.prompt
            )
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))


# ═══════════════════════════════════════════════════════════════════════════
# Main Generator Dialog
# ═══════════════════════════════════════════════════════════════════════════

LANGUAGES = [
    "Japanese", "Spanish", "French", "German", "Italian", "Portuguese",
    "Korean", "Chinese (Mandarin)", "Chinese (Cantonese)", "Russian",
    "Arabic", "Hindi", "Turkish", "Dutch", "Swedish", "Norwegian",
    "Danish", "Finnish", "Polish", "Czech", "Thai", "Vietnamese",
    "Indonesian", "Malay", "Tagalog", "Greek", "Hebrew", "Other",
]


class GeneratorDialog(QDialog):
    """Main dialog for configuring and generating sentences."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Sentence Miner — Generate Sentences")
        self.setMinimumSize(700, 650)
        self.generated_sentences = []
        self.worker = None
        self._setup_ui()
        self._load_config()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # ── Settings Section ────────────────────────────────────────────
        settings_group = QGroupBox("Settings")
        form = QFormLayout()

        # Source deck
        self.deck_combo = QComboBox()
        decks = sorted(mw.col.decks.all_names_and_ids(), key=lambda d: d.name)
        for d in decks:
            self.deck_combo.addItem(d.name, d.id)
        form.addRow("Source Deck:", self.deck_combo)

        # Target language
        self.target_lang_combo = QComboBox()
        self.target_lang_combo.setEditable(True)
        self.target_lang_combo.addItems(LANGUAGES)
        form.addRow("Language I'm Learning:", self.target_lang_combo)

        # Native language
        self.native_lang_combo = QComboBox()
        self.native_lang_combo.setEditable(True)
        self.native_lang_combo.addItems(LANGUAGES)
        self.native_lang_combo.setCurrentText("English")
        form.addRow("My Native Language:", self.native_lang_combo)

        # Interval threshold
        interval_layout = QHBoxLayout()
        self.interval_slider = QSlider(Qt.Orientation.Horizontal)
        self.interval_slider.setMinimum(1)
        self.interval_slider.setMaximum(90)
        self.interval_slider.setValue(7)
        self.interval_label = QLabel("7 days")
        self.interval_slider.valueChanged.connect(
            lambda v: self.interval_label.setText(f"{v} days")
        )
        interval_layout.addWidget(self.interval_slider)
        interval_layout.addWidget(self.interval_label)
        form.addRow("Known Word Threshold:", interval_layout)

        # Known word percentage
        known_pct_layout = QHBoxLayout()
        self.known_pct_slider = QSlider(Qt.Orientation.Horizontal)
        self.known_pct_slider.setMinimum(30)
        self.known_pct_slider.setMaximum(95)
        self.known_pct_slider.setValue(70)
        self.known_pct_label = QLabel("70%")
        self.known_pct_slider.valueChanged.connect(
            lambda v: self.known_pct_label.setText(f"{v}%")
        )
        known_pct_layout.addWidget(self.known_pct_slider)
        known_pct_layout.addWidget(self.known_pct_label)
        form.addRow("Known Words in Sentence:", known_pct_layout)

        # Cloze percentage
        cloze_pct_layout = QHBoxLayout()
        self.cloze_pct_slider = QSlider(Qt.Orientation.Horizontal)
        self.cloze_pct_slider.setMinimum(0)
        self.cloze_pct_slider.setMaximum(100)
        self.cloze_pct_slider.setValue(70)
        self.cloze_pct_label = QLabel("70% cloze / 30% new word")
        self.cloze_pct_slider.valueChanged.connect(self._update_cloze_label)
        cloze_pct_layout.addWidget(self.cloze_pct_slider)
        cloze_pct_layout.addWidget(self.cloze_pct_label)
        form.addRow("Card Type Mix:", cloze_pct_layout)

        # Sentences per batch
        self.count_spin = QSpinBox()
        self.count_spin.setMinimum(1)
        self.count_spin.setMaximum(20)
        self.count_spin.setValue(5)
        form.addRow("Sentences to Generate:", self.count_spin)

        # Reading display mode
        self.reading_mode_combo = QComboBox()
        self.reading_mode_combo.addItem("Show as Hint (parentheses/cloze)", "hint")
        self.reading_mode_combo.addItem("Show with Definition/Notes", "definition")
        self.reading_mode_combo.addItem("Don't Show", "none")
        form.addRow("Reading Display:", self.reading_mode_combo)

        # Sentence deck name
        self.sentence_deck_input = QLineEdit("AI Sentences")
        form.addRow("Sentence Deck:", self.sentence_deck_input)

        # Grammar breakdown
        self.breakdown_cb = QCheckBox("Include Grammar Breakdown")
        self.breakdown_cb.setToolTip(
            "Add a word-by-word analysis and grammatical explanation to the notes."
        )
        form.addRow("", self.breakdown_cb)

        settings_group.setLayout(form)
        layout.addWidget(settings_group)

        # ── Generate Button + Progress ──────────────────────────────────
        gen_layout = QHBoxLayout()
        self.generate_btn = QPushButton("⚡ Generate Sentences")
        self.generate_btn.setStyleSheet(
            "QPushButton { padding: 8px 20px; font-size: 14px; font-weight: bold; }"
        )
        self.generate_btn.clicked.connect(self._on_generate)
        gen_layout.addWidget(self.generate_btn)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # indeterminate
        self.progress.hide()
        gen_layout.addWidget(self.progress)

        layout.addLayout(gen_layout)

        # ── Word count info ─────────────────────────────────────────────
        self.info_label = QLabel("")
        self.info_label.setStyleSheet("color: #666;")
        layout.addWidget(self.info_label)

        # ── Results Table ───────────────────────────────────────────────
        self.results_table = QTableWidget(0, 4)
        self.results_table.setHorizontalHeaderLabels(
            ["✓", "Type", "Sentence", "Translation"]
        )
        header = self.results_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.results_table.setColumnWidth(0, 30)
        self.results_table.setColumnWidth(1, 90)
        self.results_table.hide()
        layout.addWidget(self.results_table)

        # ── Bottom Buttons ──────────────────────────────────────────────
        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch()

        self.add_btn = QPushButton("✅ Add Selected to Deck")
        self.add_btn.clicked.connect(self._on_add_selected)
        self.add_btn.hide()
        bottom_layout.addWidget(self.add_btn)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        bottom_layout.addWidget(close_btn)

        layout.addLayout(bottom_layout)

    def _update_cloze_label(self, value):
        self.cloze_pct_label.setText(f"{value}% cloze / {100 - value}% new word")

    def _load_config(self):
        """Load saved settings from config."""
        config = mw.addonManager.getConfig(ADDON_PACKAGE)
        if not config:
            return

        if config.get("source_deck"):
            idx = self.deck_combo.findText(config["source_deck"])
            if idx >= 0:
                self.deck_combo.setCurrentIndex(idx)

        if config.get("target_language"):
            self.target_lang_combo.setCurrentText(config["target_language"])

        if config.get("native_language"):
            self.native_lang_combo.setCurrentText(config["native_language"])

        if config.get("known_interval_days"):
            self.interval_slider.setValue(config["known_interval_days"])

        if config.get("known_word_percentage"):
            self.known_pct_slider.setValue(config["known_word_percentage"])

        if config.get("cloze_percentage"):
            self.cloze_pct_slider.setValue(config["cloze_percentage"])

        if config.get("sentences_per_batch"):
            self.count_spin.setValue(config["sentences_per_batch"])

        if config.get("reading_mode"):
            idx = self.reading_mode_combo.findData(config["reading_mode"])
            if idx >= 0:
                self.reading_mode_combo.setCurrentIndex(idx)

        if config.get("sentence_deck"):
            self.sentence_deck_input.setText(config["sentence_deck"])

        self.breakdown_cb.setChecked(config.get("include_breakdown", True))

    def _save_config(self):
        """Save current settings to config."""
        config = mw.addonManager.getConfig(ADDON_PACKAGE) or {}
        config["source_deck"] = self.deck_combo.currentText()
        config["target_language"] = self.target_lang_combo.currentText()
        config["native_language"] = self.native_lang_combo.currentText()
        config["known_interval_days"] = self.interval_slider.value()
        config["known_word_percentage"] = self.known_pct_slider.value()
        config["cloze_percentage"] = self.cloze_pct_slider.value()
        config["sentences_per_batch"] = self.count_spin.value()
        config["reading_mode"] = self.reading_mode_combo.currentData()
        config["sentence_deck"] = self.sentence_deck_input.text()
        config["include_breakdown"] = self.breakdown_cb.isChecked()
        mw.addonManager.writeConfig(ADDON_PACKAGE, config)

    def _on_generate(self):
        """Start sentence generation."""
        config = mw.addonManager.getConfig(ADDON_PACKAGE) or {}
        api_key = config.get("gemini_api_key", "")

        if not api_key:
            reply = QMessageBox.question(
                self,
                "API Key Required",
                "No Gemini API key found. Would you like to set one up now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                dlg = ApiKeyDialog(self)
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    config = mw.addonManager.getConfig(ADDON_PACKAGE) or {}
                    api_key = config.get("gemini_api_key", "")
                else:
                    return
            else:
                return

        if not api_key:
            return

        deck_name = self.deck_combo.currentText()
        min_interval = self.interval_slider.value()

        # Get words
        known_words = sentence_generator.get_known_words(deck_name, min_interval)
        new_words = sentence_generator.get_new_words(deck_name, min_interval)

        if not known_words:
            showWarning(
                f"No known words found in deck '{deck_name}' "
                f"with interval ≥ {min_interval} days.\n\n"
                "Try lowering the threshold or choosing a different deck."
            )
            return

        self.info_label.setText(
            f"📊 Found {len(known_words)} known words and {len(new_words)} "
            f"new/weak words in '{deck_name}'"
        )

        # Save settings
        self._save_config()

        # Build prompt (uses smart sampling with tags + priority weighting)
        prompt = sentence_generator.build_prompt(
            known_words=known_words,
            new_words=new_words,
            target_language=self.target_lang_combo.currentText(),
            native_language=self.native_lang_combo.currentText(),
            known_pct=self.known_pct_slider.value(),
            cloze_pct=self.cloze_pct_slider.value(),
            count=self.count_spin.value(),
            deck_name=deck_name,
            min_interval=min_interval,
            include_breakdown=self.breakdown_cb.isChecked(),
        )

        # Start generation in background
        self.generate_btn.setEnabled(False)
        self.generate_btn.setText("Generating...")
        self.progress.show()
        self.results_table.hide()
        self.add_btn.hide()

        model_name = config.get("gemini_model", "gemini-flash-latest")
        self.worker = GeneratorThread(api_key, model_name, prompt)
        self.worker.finished.connect(self.worker.deleteLater)
        self.worker.finished.connect(self._on_generation_complete)
        self.worker.error.connect(self._on_generation_error)
        self.worker.start()

    def _on_generation_complete(self, sentences):
        """Handle completed generation."""
        self.worker = None
        self.generate_btn.setEnabled(True)
        self.generate_btn.setText("⚡ Generate Sentences")
        self.progress.hide()

        if not sentences:
            showWarning("No sentences were generated. Please try again.")
            return

        # Deduplicate
        output_deck = self.sentence_deck_input.text().strip()
        existing_sentences = note_manager.get_existing_sentences(output_deck)
        
        unique_sentences = []
        duplicates_count = 0
        
        for s in sentences:
            normalized = note_manager.normalize_sentence(s.get("sentence", ""))
            if normalized and normalized not in existing_sentences:
                unique_sentences.append(s)
            else:
                duplicates_count += 1
        
        if duplicates_count > 0:
            showWarning(
                f"Filtered out {duplicates_count} duplicate sentence(s) "
                "that already exist in your deck."
            )
            
        if not unique_sentences:
            showWarning("All generated sentences were duplicates. Try again!")
            return

        self.generated_sentences = unique_sentences
        self._populate_results(unique_sentences)

    def _on_generation_error(self, error_msg):
        """Handle generation error."""
        self.worker = None
        self.generate_btn.setEnabled(True)
        self.generate_btn.setText("⚡ Generate Sentences")
        self.progress.hide()
        showWarning(f"Generation error:\n{error_msg}")

    def _populate_results(self, sentences):
        """Fill the results table with generated sentences."""
        self.results_table.setRowCount(len(sentences))

        for row, s in enumerate(sentences):
            # Checkbox
            cb = QCheckBox()
            cb.setChecked(True)
            self.results_table.setCellWidget(row, 0, cb)

            # Type badge
            card_type = s.get("type", "unknown")
            type_item = QTableWidgetItem(
                "🔲 Cloze" if card_type == "cloze" else "🆕 New"
            )
            type_item.setFlags(type_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.results_table.setItem(row, 1, type_item)

            # Sentence
            sentence_text = s.get("sentence", "")
            sentence_item = QTableWidgetItem(sentence_text)
            sentence_item.setFlags(sentence_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.results_table.setItem(row, 2, sentence_item)

            # Translation
            translation_item = QTableWidgetItem(s.get("translation", ""))
            translation_item.setFlags(
                translation_item.flags() & ~Qt.ItemFlag.ItemIsEditable
            )
            self.results_table.setItem(row, 3, translation_item)

        self.results_table.resizeRowsToContents()
        self.results_table.show()
        self.add_btn.show()

    def reject(self):
        """Cleanup on dialog close."""
        if self.worker:
            try:
                if self.worker.isRunning():
                    self.worker.terminate()
                    self.worker.wait()
            except:
                pass
            self.worker = None
        super().reject()

    def _on_add_selected(self):
        """Add selected sentences to the Anki deck."""
        deck_name = self.sentence_deck_input.text().strip()
        if not deck_name:
            showWarning("Please enter a sentence deck name.")
            return

        # Ensure note types exist
        note_manager.ensure_note_types_exist()

        added_count = 0
        for row in range(self.results_table.rowCount()):
            cb = self.results_table.cellWidget(row, 0)
            if not cb or not cb.isChecked():
                continue

            s = self.generated_sentences[row]
            card_type = s.get("type", "new_word")
            reading_mode = self.reading_mode_combo.currentData()

            if card_type == "cloze":
                note_id = note_manager.add_cloze_note(deck_name, s, reading_mode)
            else:
                note_id = note_manager.add_basic_note(deck_name, s, reading_mode)

            if note_id:
                added_count += 1

        if added_count > 0:
            mw.reset()
            tooltip(f"✅ Added {added_count} sentences to '{deck_name}'!")

            # Clear the results
            self.results_table.setRowCount(0)
            self.results_table.hide()
            self.add_btn.hide()
            self.generated_sentences = []
        else:
            showWarning("No sentences were added. Please check your selection.")
