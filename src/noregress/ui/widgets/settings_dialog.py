"""Settings dialog — configure LLM provider, languages, and ignore patterns.

A tabbed dialog with three pages:
1. LLM: provider selection, auth method (none / API key / env var), model, temperature.
2. Languages: checkboxes for enabled tree-sitter languages.
3. Ignore: editable list of ignore patterns (gitignore-style).
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from noregress.config.settings import LLMConfig, Settings

# Available LLM providers — (value, label, default_env_var, default_api_base)
_PROVIDERS = [
    ("ollama", "Ollama (local)", "", "http://localhost:11434"),
    ("openai", "OpenAI API", "OPENAI_API_KEY", ""),
    ("anthropic", "Anthropic API", "ANTHROPIC_API_KEY", ""),
    ("groq", "Groq API", "GROQ_API_KEY", ""),
    ("together_ai", "Together AI", "TOGETHERAI_API_KEY", ""),
    ("azure", "Azure OpenAI", "AZURE_API_KEY", ""),
    ("cohere", "Cohere", "COHERE_API_KEY", ""),
    ("mistral", "Mistral AI", "MISTRAL_API_KEY", ""),
    ("deepseek", "DeepSeek", "DEEPSEEK_API_KEY", ""),
    ("perplexity", "Perplexity AI", "PERPLEXITY_API_KEY", ""),
    ("xai", "xAI (Grok)", "XAI_API_KEY", ""),
    ("gemini", "Google Gemini", "GEMINI_API_KEY", ""),
    ("huggingface", "Hugging Face", "HUGGINGFACE_API_KEY", ""),
]

# Latest models per provider — (model_id, display_label)
# Updated July 2026 based on provider documentation.
# The first entry is the default model for each provider.
_PROVIDER_MODELS: dict[str, list[tuple[str, str]]] = {
    "ollama": [
        ("qwen2.5-coder:7b", "Qwen2.5 Coder 7B (coding, lightweight)"),
        ("qwen2.5-coder:32b", "Qwen2.5 Coder 32B (coding, powerful)"),
        ("deepseek-coder-v2", "DeepSeek Coder V2 (coding)"),
        ("deepseek-r1", "DeepSeek R1 (reasoning)"),
        ("llama3.3", "Llama 3.3 (general)"),
        ("qwen3", "Qwen 3 (general)"),
        ("codestral", "Codestral 22B (Mistral coding)"),
        ("gpt-oss:120b", "GPT-OSS 120B (OpenAI open-weight)"),
        ("gpt-oss:20b", "GPT-OSS 20B (OpenAI open-weight, fast)"),
        ("mistral-large", "Mistral Large (general)"),
        ("devstral-small-2", "Devstral Small 2 (Mistral agentic coding)"),
        ("phi4", "Phi 4 (Microsoft, general)"),
        ("gemma3:27b", "Gemma 3 27B (Google, general)"),
    ],
    "openai": [
        ("gpt-4o", "GPT-4o (multimodal, recommended)"),
        ("gpt-4.1", "GPT-4.1 (coding, 1M context)"),
        ("gpt-4.1-mini", "GPT-4.1 mini (fast, cheaper)"),
        ("gpt-4.1-nano", "GPT-4.1 nano (fastest, cheapest)"),
        ("o3", "o3 (advanced reasoning)"),
        ("o3-mini", "o3-mini (reasoning, cheaper)"),
        ("o3-pro", "o3-pro (most powerful reasoning)"),
    ],
    "anthropic": [
        ("claude-opus-4-8", "Claude Opus 4.8 (most capable, May 2026)"),
        ("claude-sonnet-4-6", "Claude Sonnet 4.6 (balanced)"),
        ("claude-haiku-4-5-20251001", "Claude Haiku 4.5 (fast, cheap)"),
        ("claude-3-5-sonnet-20241022", "Claude 3.5 Sonnet (legacy, stable)"),
        ("claude-3-5-haiku-20241022", "Claude 3.5 Haiku (legacy, fast)"),
    ],
    "groq": [
        ("llama-3.3-70b-versatile", "Llama 3.3 70B Versatile (recommended)"),
        ("llama-3.1-8b-instant", "Llama 3.1 8B Instant (fast)"),
        ("openai/gpt-oss-120b", "GPT-OSS 120B (OpenAI open-weight)"),
        ("openai/gpt-oss-20b", "GPT-OSS 20B (fast)"),
    ],
    "together_ai": [
        ("meta-llama/Llama-3.3-70B-Instruct-Turbo", "Llama 3.3 70B Turbo"),
        ("Qwen/Qwen2.5-Coder-32B-Instruct", "Qwen2.5 Coder 32B"),
        ("meta-llama/Meta-Llama-3.1-405B-Instruct-Turbo", "Llama 3.1 405B (largest)"),
        ("deepseek-ai/DeepSeek-R1", "DeepSeek R1 (reasoning)"),
    ],
    "azure": [
        ("gpt-4o", "GPT-4o"),
        ("gpt-4.1", "GPT-4.1"),
        ("gpt-4.1-mini", "GPT-4.1 mini"),
        ("o3", "o3 (reasoning)"),
        ("o3-mini", "o3-mini (reasoning)"),
    ],
    "cohere": [
        ("command-a", "Command A (latest, recommended)"),
        ("command-r-plus", "Command R+ (powerful)"),
        ("command-r", "Command R (balanced)"),
    ],
    "mistral": [
        ("mistral-large-latest", "Mistral Large (most capable)"),
        ("codestral-latest", "Codestral (coding, 128K context)"),
        ("devstral-small-2-24b", "Devstral Small 2 (agentic coding)"),
        ("mistral-small-latest", "Mistral Small (fast, cheap)"),
        ("open-mistral-nemo", "Mistral Nemo (open, 128K)"),
    ],
    "deepseek": [
        ("deepseek-chat", "DeepSeek Chat (general, recommended)"),
        ("deepseek-coder", "DeepSeek Coder (coding)"),
        ("deepseek-reasoner", "DeepSeek Reasoner (reasoning + thinking)"),
    ],
    "perplexity": [
        ("llama-3.1-sonar-large-128k-online", "Sonar Large 128K Online (with web search)"),
        ("llama-3.1-sonar-small-128k-online", "Sonar Small 128K Online"),
        ("llama-3.1-sonar-huge-128k-online", "Sonar Huge 128K Online"),
    ],
    "xai": [
        ("grok-4-1-fast-reasoning", "Grok 4.1 Fast Reasoning (latest)"),
        ("grok-4-1-fast-non-reasoning", "Grok 4.1 Fast Non-Reasoning"),
        ("grok-4-0709", "Grok 4 (full power)"),
        ("grok-code-fast-1", "Grok Code Fast (code-optimized)"),
        ("grok-3", "Grok 3"),
        ("grok-3-mini", "Grok 3 Mini (cheaper)"),
    ],
    "gemini": [
        ("gemini-3.1-pro", "Gemini 3.1 Pro (latest, Feb 2026)"),
        ("gemini-3-flash", "Gemini 3 Flash (fast)"),
        ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite (cheapest)"),
        ("gemini-2.5-pro", "Gemini 2.5 Pro (1M context)"),
        ("gemini-2.5-flash", "Gemini 2.5 Flash (balanced)"),
        ("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite (cheap)"),
    ],
    "huggingface": [
        ("meta-llama/Meta-Llama-3.1-8B-Instruct", "Llama 3.1 8B Instruct"),
        ("Qwen/Qwen2.5-Coder-32B-Instruct", "Qwen2.5 Coder 32B"),
        ("mistralai/Codestral-22B-v0.1", "Codestral 22B"),
        ("deepseek-ai/DeepSeek-Coder-V2-Lite-Instruct", "DeepSeek Coder V2 Lite"),
    ],
}

# All supported languages (must match ParserRegistry._EXT_TO_LANG values)
_ALL_LANGUAGES = [
    "python", "javascript", "typescript", "java", "csharp",
    "go", "c", "cpp", "rust", "ruby", "php", "swift",
    "kotlin", "scala", "lua", "bash", "yaml",
]

# Auth method choices — (value, label)
_AUTH_METHODS = [
    ("none", "No authentication (local)"),
    ("api_key", "API Key (stored securely)"),
    ("env_var", "Environment variable"),
]


class SettingsDialog(QDialog):
    """Modal dialog for editing application settings.

    On accept, the modified settings are accessible via ``self.settings``.
    """

    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings  # Will be modified in-place on accept

        self.setWindowTitle("Settings")
        self.resize(600, 550)

        self._build_ui()
        self._load_values()

    # --- UI construction ------------------------------------------------------

    def _build_ui(self) -> None:
        """Build the tabbed dialog layout."""
        layout = QVBoxLayout(self)
        tabs = QTabWidget()

        # Chaque onglet est scrollable : sans cela, la taille minimale imposée
        # par le contenu (l'onglet LLM dépasse 900 px de haut) force Qt à
        # recaler le dialogue ("Unable to set geometry" sous Windows).
        tabs.addTab(self._scrollable(self._build_llm_tab()), "LLM Provider")
        tabs.addTab(self._scrollable(self._build_languages_tab()), "Languages")
        tabs.addTab(self._scrollable(self._build_ignore_tab()), "Ignore Patterns")

        layout.addWidget(tabs)

        # OK / Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _scrollable(tab: QWidget) -> QScrollArea:
        """Wrap a tab in a scroll area so it never dictates the dialog size."""
        scroll = QScrollArea()
        scroll.setWidget(tab)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        return scroll

    # --- LLM tab --------------------------------------------------------------

    def _build_llm_tab(self) -> QWidget:
        """Build the LLM configuration tab."""
        tab = QWidget()
        form = QFormLayout(tab)

        # Provider dropdown
        self.combo_provider = QComboBox()
        for value, label, _env, _base in _PROVIDERS:
            self.combo_provider.addItem(label, userData=value)
        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("Provider:", self.combo_provider)

        # Model — editable dropdown populated per provider
        self.combo_model = QComboBox()
        self.combo_model.setEditable(True)
        self.combo_model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        # Update temperature UI when the model selection changes
        self.combo_model.currentIndexChanged.connect(self._on_model_changed)
        self.combo_model.currentTextChanged.connect(self._on_model_text_changed)
        form.addRow("Model:", self.combo_model)

        # API base URL
        self.edit_api_base = QLineEdit()
        self.edit_api_base.setPlaceholderText("http://localhost:11434 (for Ollama)")
        form.addRow("API Base:", self.edit_api_base)

        # --- Authentication section ---
        auth_group = QGroupBox("Authentication")
        auth_layout = QVBoxLayout(auth_group)

        # Auth method dropdown
        auth_method_row = QHBoxLayout()
        auth_method_row.addWidget(QLabel("Method:"))
        self.combo_auth_method = QComboBox()
        for value, label in _AUTH_METHODS:
            self.combo_auth_method.addItem(label, userData=value)
        self.combo_auth_method.currentIndexChanged.connect(self._on_auth_method_changed)
        auth_method_row.addWidget(self.combo_auth_method, 1)
        auth_layout.addLayout(auth_method_row)

        # Stacked widget for auth-specific fields
        self.auth_stack = QStackedWidget()

        # Page 0: No auth
        page_none = QWidget()
        page_none_layout = QVBoxLayout(page_none)
        page_none_layout.addWidget(QLabel("No authentication needed for local Ollama."))
        self.auth_stack.addWidget(page_none)

        # Page 1: API Key
        page_key = QWidget()
        page_key_layout = QFormLayout(page_key)
        self.edit_api_key = QLineEdit()
        self.edit_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_api_key.setPlaceholderText("Paste your API key here (sk-...)")
        page_key_layout.addRow("API Key:", self.edit_api_key)

        # Show/hide key toggle
        self.chk_show_key = QCheckBox("Show key")
        self.chk_show_key.toggled.connect(self._on_show_key_toggled)
        page_key_layout.addRow("", self.chk_show_key)

        # Key status label
        self._key_status = QLabel("")
        self._key_status.setStyleSheet("color: #888; font-size: 11px;")
        page_key_layout.addRow("", self._key_status)

        self.auth_stack.addWidget(page_key)

        # Page 2: Environment variable
        page_env = QWidget()
        page_env_layout = QFormLayout(page_env)
        self.edit_env_var = QLineEdit()
        self.edit_env_var.setPlaceholderText("e.g. OPENAI_API_KEY")
        page_env_layout.addRow("Env Var:", self.edit_env_var)

        self._env_status = QLabel("")
        self._env_status.setStyleSheet("color: #888; font-size: 11px;")
        page_env_layout.addRow("", self._env_status)

        self.auth_stack.addWidget(page_env)

        auth_layout.addWidget(self.auth_stack)
        form.addRow(auth_group)

        # --- Generation parameters ---
        params_group = QGroupBox("Generation Parameters")
        params_form = QFormLayout(params_group)

        self.spin_temperature = QDoubleSpinBox()
        self.spin_temperature.setRange(0.0, 2.0)
        self.spin_temperature.setSingleStep(0.1)
        self.spin_temperature.setDecimals(1)
        params_form.addRow("Temperature:", self.spin_temperature)

        # Label shown when temperature is disabled (reasoning/thinking models)
        self._temp_hint = QLabel("")
        self._temp_hint.setStyleSheet("color: #e80; font-size: 11px;")
        self._temp_hint.setWordWrap(True)
        params_form.addRow("", self._temp_hint)

        self.spin_max_tokens = QSpinBox()
        self.spin_max_tokens.setRange(256, 32768)
        self.spin_max_tokens.setSingleStep(256)
        params_form.addRow("Max Tokens:", self.spin_max_tokens)

        self.spin_timeout = QSpinBox()
        self.spin_timeout.setRange(10, 600)
        self.spin_timeout.setSingleStep(10)
        self.spin_timeout.setSuffix(" s")
        params_form.addRow("Timeout:", self.spin_timeout)

        form.addRow(params_group)

        # Health check button
        self.btn_health = QPushButton("Test Connection")
        self.btn_health.clicked.connect(self._on_health_check)
        form.addRow("", self.btn_health)

        self._health_label = QLabel("")
        self._health_label.setStyleSheet("color: #888;")
        form.addRow("", self._health_label)

        return tab

    # --- Languages tab --------------------------------------------------------

    def _build_languages_tab(self) -> QWidget:
        """Build the language selection tab."""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        info = QLabel("Select which languages to analyze with tree-sitter AST parsing:")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.lang_checks: dict[str, QCheckBox] = {}
        for lang in _ALL_LANGUAGES:
            cb = QCheckBox(lang)
            self.lang_checks[lang] = cb
            layout.addWidget(cb)

        layout.addStretch()
        return tab

    # --- Ignore tab -----------------------------------------------------------

    def _build_ignore_tab(self) -> QWidget:
        """Build the ignore patterns tab."""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        info = QLabel(
            "Patterns to exclude from folder comparison (gitignore-style).\n"
            "One pattern per line."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.edit_ignores = QPlainTextEdit()
        self.edit_ignores.setPlaceholderText("*.pyc\n__pycache__/\n.git/\nnode_modules/")
        layout.addWidget(self.edit_ignores)

        return tab

    # --- Dynamic UI updates ---------------------------------------------------

    def _on_provider_changed(self, _index: int) -> None:
        """When the provider changes, update defaults (model, env var, API base, auth).

        Auto-fills the model name, env var name, and API base URL with
        sensible defaults for the newly selected provider. Only overwrites
        fields that still contain the *previous* provider's default — if the
        user has manually edited a field, it is preserved.
        """
        provider = self.combo_provider.currentData()

        # Find the provider's defaults (env var, api base)
        defaults = next(
            (p for p in _PROVIDERS if p[0] == provider),
            (provider, provider, "", ""),
        )
        _val, _label, default_env, default_base = defaults

        # --- Repopulate model dropdown for this provider ---
        self._populate_model_dropdown(provider)

        # Update API base if the current value is a known default
        all_default_bases = {p[3] for p in _PROVIDERS}
        if self.edit_api_base.text().strip() in all_default_bases:
            self.edit_api_base.setText(default_base)

        # Auto-fill env var name if empty or if it was a previous provider's default
        all_default_envs = {p[2] for p in _PROVIDERS if p[2]}
        current_env = self.edit_env_var.text().strip()
        if not current_env or current_env in all_default_envs:
            self.edit_env_var.setText(default_env)

        # Auto-select auth method based on provider
        if provider == "ollama":
            self.combo_auth_method.setCurrentIndex(0)  # None
        else:
            # If there's a key in keyring, use api_key; else prefer env_var
            from noregress.llm.secrets import has_api_key

            if has_api_key(provider):
                self.combo_auth_method.setCurrentIndex(1)  # API key
            else:
                self.combo_auth_method.setCurrentIndex(2)  # Env var

        self._update_env_status()
        self._update_key_status()

    def _populate_model_dropdown(self, provider: str) -> None:
        """Fill the model combo with the latest models for the given provider.

        Preserves the current model text if it's not empty and not a known
        default — the user may have typed a custom model name.
        """
        models = _PROVIDER_MODELS.get(provider, [])

        # Remember the current text to restore if it's a custom value
        current_text = self.combo_model.currentText().strip()

        self.combo_model.clear()
        for model_id, label in models:
            self.combo_model.addItem(label, userData=model_id)

        # Decide what to select:
        # - If the current text matches a known model for this provider, keep it
        # - Otherwise select the first entry (the recommended default)
        known_ids = {m[0] for m in models}
        if current_text and current_text in known_ids:
            # Find and select the matching item
            for i in range(self.combo_model.count()):
                if self.combo_model.itemData(i) == current_text:
                    self.combo_model.setCurrentIndex(i)
                    return
            # If not found by data, try by text
            self.combo_model.setEditText(current_text)
        else:
            # Select the first (recommended) model
            self.combo_model.setCurrentIndex(0)

        # Update temperature UI for the new model
        self._update_temperature_state()

    def _on_model_changed(self, _index: int) -> None:
        """Called when the user selects a different model in the dropdown."""
        self._update_temperature_state()

    def _on_model_text_changed(self, _text: str) -> None:
        """Called when the user types a custom model name."""
        self._update_temperature_state()

    def _update_temperature_state(self) -> None:
        """Enable/disable the temperature control based on the selected model.

        Reasoning/thinking models (Claude Opus 4.8, o-series, DeepSeek Reasoner)
        do not support temperature — only temperature=1 is accepted. We disable
        the spin box and show a hint so the user understands why.
        """
        from noregress.llm.factory import supports_temperature

        provider = self.combo_provider.currentData()
        model = self._get_selected_model()

        if supports_temperature(provider, model):
            self.spin_temperature.setEnabled(True)
            self._temp_hint.setText("")
        else:
            self.spin_temperature.setEnabled(False)
            self.spin_temperature.setValue(1.0)
            self._temp_hint.setText(
                f"⚠ '{model}' is a reasoning/thinking model — "
                f"temperature is fixed at 1.0 and cannot be changed."
            )

    def _on_auth_method_changed(self, _index: int) -> None:
        """Switch the auth fields page based on the selected method."""
        method = self.combo_auth_method.currentData()
        if method == "none":
            self.auth_stack.setCurrentIndex(0)
        elif method == "api_key":
            self.auth_stack.setCurrentIndex(1)
            self._update_key_status()
        elif method == "env_var":
            self.auth_stack.setCurrentIndex(2)
            self._update_env_status()

    def _on_show_key_toggled(self, checked: bool) -> None:
        """Toggle API key visibility."""
        self.edit_api_key.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _update_key_status(self) -> None:
        """Show whether a key is already stored in the keychain."""
        from noregress.llm.secrets import has_api_key, is_keyring_available

        provider = self.combo_provider.currentData()
        if has_api_key(provider):
            self._key_status.setText("✓ A key is already stored securely.")
            self._key_status.setStyleSheet("color: #4a9; font-size: 11px;")
        elif is_keyring_available():
            self._key_status.setText("No key stored yet. Paste one above.")
            self._key_status.setStyleSheet("color: #888; font-size: 11px;")
        else:
            self._key_status.setText("⚠ Keychain unavailable — key will be stored in a local file.")
            self._key_status.setStyleSheet("color: #e80; font-size: 11px;")

    def _update_env_status(self) -> None:
        """Show whether the configured env var is set."""
        import os

        env_var = self.edit_env_var.text().strip()
        if not env_var:
            self._env_status.setText("Enter the environment variable name.")
            self._env_status.setStyleSheet("color: #888; font-size: 11px;")
            return

        if os.environ.get(env_var):
            self._env_status.setText(f"✓ '{env_var}' is set in the environment.")
            self._env_status.setStyleSheet("color: #4a9; font-size: 11px;")
        else:
            self._env_status.setText(f"✗ '{env_var}' is not set in the current environment.")
            self._env_status.setStyleSheet("color: #e44; font-size: 11px;")

    # --- Load / save ----------------------------------------------------------

    def _load_values(self) -> None:
        """Populate the dialog fields from the current settings."""
        llm = self.settings.llm

        # Provider — set index and explicitly repopulate models.
        # We can't rely on currentIndexChanged alone because if the
        # provider is already at index 0 (default), the signal won't fire.
        index = self.combo_provider.findData(llm.provider)
        provider_idx = index if index >= 0 else 0
        self.combo_provider.setCurrentIndex(provider_idx)
        self._populate_model_dropdown(self.combo_provider.itemData(provider_idx))

        # Model — set the saved model text (may be a custom one not in the list)
        # If the saved model is in the dropdown, select it; otherwise set as text
        model_found = False
        for i in range(self.combo_model.count()):
            if self.combo_model.itemData(i) == llm.model:
                self.combo_model.setCurrentIndex(i)
                model_found = True
                break
        if not model_found and llm.model:
            self.combo_model.setEditText(llm.model)

        # API base
        self.edit_api_base.setText(llm.api_base)

        # Auth method
        auth_index = self.combo_auth_method.findData(llm.auth_method)
        self.combo_auth_method.setCurrentIndex(auth_index if auth_index >= 0 else 0)

        # API key field (transient — may be empty if stored in keyring)
        self.edit_api_key.setText(llm.api_key)
        self.edit_env_var.setText(llm.env_var_name)

        # Generation params
        self.spin_temperature.setValue(llm.temperature)
        self.spin_max_tokens.setValue(llm.max_tokens)
        self.spin_timeout.setValue(llm.timeout)

        # Update temperature state AFTER setting the value, so that
        # reasoning models correctly force temperature to 1.0 and disable
        # the control (overriding any saved value from a previous config).
        self._update_temperature_state()

        # Languages
        for lang, cb in self.lang_checks.items():
            cb.setChecked(lang in self.settings.enabled_languages)

        # Ignore patterns
        self.edit_ignores.setPlainText("\n".join(self.settings.ignore_patterns))

        # Update status labels
        self._update_key_status()
        self._update_env_status()

    def _get_selected_model(self) -> str:
        """Extract the model ID from the combo box.

        If the user selected an item from the dropdown, returns the
        ``userData`` (the raw model ID). If they typed a custom name,
        returns the current text instead.
        """
        data = self.combo_model.currentData()
        if data and self.combo_model.currentIndex() >= 0:
            return str(data)
        return self.combo_model.currentText().strip()

    def _on_accept(self) -> None:
        """Save the dialog values into the settings object.

        If auth_method is "api_key" and a key was typed, it will be
        stored in keyring by ``create_provider`` on first use. We also
        store it immediately here for responsiveness.
        """
        auth_method = self.combo_auth_method.currentData()
        api_key_typed = self.edit_api_key.text().strip()

        # If the user typed a new API key, store it in keyring now
        if auth_method == "api_key" and api_key_typed:
            from noregress.llm.secrets import store_api_key

            store_api_key(self.combo_provider.currentData(), api_key_typed)

        self.settings.llm = LLMConfig(
            provider=self.combo_provider.currentData(),
            model=self._get_selected_model(),
            api_base=self.edit_api_base.text().strip(),
            auth_method=auth_method,
            api_key=api_key_typed,  # Transient — cleared on save()
            env_var_name=self.edit_env_var.text().strip(),
            temperature=self.spin_temperature.value(),
            max_tokens=self.spin_max_tokens.value(),
            timeout=self.spin_timeout.value(),
        )

        self.settings.enabled_languages = [
            lang for lang, cb in self.lang_checks.items() if cb.isChecked()
        ]

        self.settings.ignore_patterns = [
            line.strip()
            for line in self.edit_ignores.toPlainText().splitlines()
            if line.strip()
        ]

        self.settings.save()
        self.accept()

    def _on_health_check(self) -> None:
        """Test the LLM connection with the current dialog values."""
        auth_method = self.combo_auth_method.currentData()
        api_key_typed = self.edit_api_key.text().strip()

        # If a new key was typed, store it first so resolve_api_key can find it
        if auth_method == "api_key" and api_key_typed:
            from noregress.llm.secrets import store_api_key

            store_api_key(self.combo_provider.currentData(), api_key_typed)

        temp_config = LLMConfig(
            provider=self.combo_provider.currentData(),
            model=self._get_selected_model(),
            api_base=self.edit_api_base.text().strip(),
            auth_method=auth_method,
            api_key=api_key_typed,
            env_var_name=self.edit_env_var.text().strip(),
            timeout=10,
        )

        self._health_label.setText("Testing…")
        self._health_label.setStyleSheet("color: #888;")
        self.btn_health.setEnabled(False)

        # Le test réseau (jusqu'à 10 s de timeout) tourne hors du thread UI.
        from noregress.ui.workers.health_worker import HealthCheckWorker

        self._health_worker = HealthCheckWorker(temp_config)
        self._health_worker.result.connect(self._on_health_result)
        self._health_worker.finished.connect(self._health_worker.deleteLater)
        self._health_worker.start()

    def _on_health_result(self, ok: bool, error: str) -> None:
        """Display the health check outcome (signal from the worker thread)."""
        self.btn_health.setEnabled(True)
        if ok:
            self._health_label.setText("✓ Connection successful")
            self._health_label.setStyleSheet("color: #4a9;")
        elif error:
            self._health_label.setText(f"✗ Error: {error}")
            self._health_label.setStyleSheet("color: #e44;")
        else:
            self._health_label.setText("✗ Connection failed — check settings and auth")
            self._health_label.setStyleSheet("color: #e44;")
