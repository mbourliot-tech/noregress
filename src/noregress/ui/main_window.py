"""Main application window — QMainWindow with the full three-pane layout.

Layout:
  +----------------------------------------------------------+
  |  Menu bar: File | View | Analyze | Help                  |
  |  Toolbar: [Open Repo] [Open Folders] | [Run Diff] | [Analyze]
  +----------------------------------------------------------+
  |  Source selector bar (ref A / ref B or folder A / B)     |
  +----------------+-------------------+---------------------+
  |                |                   |                     |
  |  File tree     |  Diff view        |  Impact panel       |
  |  (QTreeView)   |  (split panes)    |  (QListWidget)      |
  |                |                   |                     |
  +----------------+-------------------+---------------------+
  |  Status bar: file counts | analysis progress             |
  +----------------------------------------------------------+
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QStatusBar,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from noregress.config.settings import Settings
from noregress.core.diff.models import DiffResult, FileDiff
from noregress.core.fs import FSAdapter
from noregress.core.git import GitAdapter
from noregress.ui.widgets.file_tree import FileTreeModel
from noregress.ui.widgets.ref_selector import RefSelectorDialog
from noregress.ui.workers.diff_worker import DiffWorker

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Main application window — orchestrates all UI components.

    Manages the source selection state (Git adapter + refs, or FS adapter),
    launches diff workers in background threads, and displays results in
    the three-pane layout.
    """

    # --- Signals for worker communication ---

    diff_requested = Signal(str, str, str)  # source_type, ref_a, ref_b

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings

        # Source state
        self._diff_result: DiffResult | None = None
        self._impact_report = None  # ImpactReport (set after analysis)
        self._coverage_trace = None  # CoverageTrace (set when a report is loaded)
        # Scénario dépendance : projet appelant où chercher les usages
        # (les deux sources comparées étant les versions de la dépendance)
        self._project_dir: str | None = None
        self._git_adapter: GitAdapter | None = None
        self._fs_adapter: FSAdapter | None = None
        self._zip_adapter = None  # ZipAdapter (set when comparing ZIPs)
        self._source_type: str | None = None  # "git" or "folder"
        self._ref_a: str | None = None
        self._ref_b: str | None = None

        # Worker state
        self._diff_worker: DiffWorker | None = None
        self._impact_worker = None

        self.setWindowTitle("noregress — Non-regression Analyzer")
        self.resize(1400, 900)

        self._build_menu_bar()
        self._build_toolbar()
        self._build_central_widget()
        self._build_status_bar()

        self._apply_theme()
        self._restore_layout()
        self._update_action_states()

    # --- Menu bar ------------------------------------------------------------

    def _build_menu_bar(self) -> None:
        """Build the top menu bar with File / View / Analyze / Help menus."""
        menubar = self.menuBar()

        # --- File menu ---
        file_menu = menubar.addMenu("&Fichier")

        self.action_open_repo = QAction("Ouvrir un dépôt Git…", self)
        self.action_open_repo.setShortcut(QKeySequence("Ctrl+G"))
        self.action_open_repo.triggered.connect(self._on_open_repo)
        file_menu.addAction(self.action_open_repo)

        self.action_open_folders = QAction("Ouvrir des dossiers à comparer…", self)
        self.action_open_folders.setShortcut(QKeySequence("Ctrl+O"))
        self.action_open_folders.triggered.connect(self._on_open_folders)
        file_menu.addAction(self.action_open_folders)

        self.action_open_zips = QAction("Ouvrir des archives ZIP à comparer…", self)
        self.action_open_zips.setShortcut(QKeySequence("Ctrl+Z"))
        self.action_open_zips.triggered.connect(self._on_open_zips)
        file_menu.addAction(self.action_open_zips)

        file_menu.addSeparator()

        self.action_export_html = QAction("Exporter le rapport (HTML)…", self)
        self.action_export_html.setShortcut(QKeySequence("Ctrl+E"))
        self.action_export_html.triggered.connect(self._on_export_html)
        file_menu.addAction(self.action_export_html)

        self.action_export_md = QAction("Exporter le rapport (Markdown)…", self)
        self.action_export_md.triggered.connect(self._on_export_markdown)
        file_menu.addAction(self.action_export_md)

        file_menu.addSeparator()

        self.action_quit = QAction("Quitter", self)
        self.action_quit.setShortcut(QKeySequence("Ctrl+Q"))
        self.action_quit.triggered.connect(self.close)
        file_menu.addAction(self.action_quit)

        # --- View menu ---
        self.view_menu = menubar.addMenu("&Affichage")

        # Theme actions
        self.action_theme_dark = QAction("Thème sombre", self, checkable=True)
        self.action_theme_light = QAction("Thème clair", self, checkable=True)
        theme_group = QActionGroup(self)
        theme_group.addAction(self.action_theme_dark)
        theme_group.addAction(self.action_theme_light)
        self.action_theme_dark.setChecked(self.settings.theme == "dark")
        self.action_theme_light.setChecked(self.settings.theme == "light")
        self.action_theme_dark.triggered.connect(lambda: self._set_theme("dark"))
        self.action_theme_light.triggered.connect(lambda: self._set_theme("light"))
        self.view_menu.addAction(self.action_theme_dark)
        self.view_menu.addAction(self.action_theme_light)

        self.view_menu.addSeparator()

        # --- Analyze menu ---
        analyze_menu = menubar.addMenu("&Analyse")

        self.action_run_diff = QAction("Lancer le diff", self)
        self.action_run_diff.setShortcut(QKeySequence("Ctrl+D"))
        self.action_run_diff.triggered.connect(self._on_run_diff)
        analyze_menu.addAction(self.action_run_diff)

        self.action_analyze_impact = QAction("Analyser les effets de bord (LLM)…", self)
        self.action_analyze_impact.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.action_analyze_impact.triggered.connect(self._on_analyze_impact)
        analyze_menu.addAction(self.action_analyze_impact)

        self.action_load_coverage = QAction("Charger un rapport de couverture…", self)
        self.action_load_coverage.setToolTip(
            "Rapport de couverture (coverage.py JSON, LCOV, Cobertura XML) — "
            "croise le diff avec votre trace de tests pour repérer les "
            "symboles modifiés jamais exécutés"
        )
        self.action_load_coverage.triggered.connect(self._on_load_coverage)
        analyze_menu.addAction(self.action_load_coverage)

        self.action_set_project_dir = QAction("Définir le projet appelant…", self)
        self.action_set_project_dir.setToolTip(
            "Scénario montée de version d'une dépendance : les sources comparées "
            "sont les versions de la dépendance, et les usages des symboles "
            "modifiés sont cherchés dans ce projet (le code appelant)"
        )
        self.action_set_project_dir.triggered.connect(self._on_set_project_dir)
        analyze_menu.addAction(self.action_set_project_dir)

        self.action_chat = QAction("Interroger le LLM…", self)
        self.action_chat.setShortcut(QKeySequence("Ctrl+K"))
        self.action_chat.triggered.connect(self._on_chat)
        analyze_menu.addAction(self.action_chat)

        analyze_menu.addSeparator()

        self.action_settings = QAction("Paramètres…", self)
        self.action_settings.triggered.connect(self._on_settings)
        analyze_menu.addAction(self.action_settings)

        # --- Help menu ---
        help_menu = menubar.addMenu("&Aide")
        self.action_about = QAction("À propos", self)
        self.action_about.triggered.connect(self._on_about)
        help_menu.addAction(self.action_about)

    # --- Toolbar -------------------------------------------------------------

    def _build_toolbar(self) -> None:
        """Build the main toolbar with primary actions."""
        toolbar = self.addToolBar("Main")
        # Requis par QMainWindow.saveState() pour sauver/restaurer la disposition
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(False)
        toolbar.addAction(self.action_open_repo)
        toolbar.addAction(self.action_open_folders)
        toolbar.addAction(self.action_open_zips)
        toolbar.addSeparator()
        toolbar.addAction(self.action_run_diff)
        toolbar.addAction(self.action_analyze_impact)
        toolbar.addAction(self.action_chat)

    # --- Central widget & dock windows ----------------------------------------

    def _build_central_widget(self) -> None:
        """Build the professional dock-based layout.

        Three dockable panels around a central diff view:
        - Left dock:   File tree (Explorer)
        - Right dock:  Impact analysis panel
        - Bottom dock: Source info bar + status

        All docks are movable, resizable, closable, and floatable
        (can be detached from the main window). The user can rearrange
        them freely, and the layout is restored on next launch.
        """
        # --- Central widget: the diff view (always visible) ---
        from noregress.ui.widgets.diff_view import DiffView

        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        # Source selector bar at the top of the central area
        self.source_label = QLabel(
            "Aucune source sélectionée — ouvre un repo Git, des dossiers ou des ZIPs pour commencer."
        )
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source_label.setStyleSheet(
            "padding: 10px; color: #888; font-size: 13px; "
            "background-color: #2d2d30; border-bottom: 1px solid #3c3c3c;"
        )
        central_layout.addWidget(self.source_label)

        # The diff view fills the central area
        self.diff_view = DiffView()
        central_layout.addWidget(self.diff_view, 1)

        self.setCentralWidget(central)

        # --- Left dock: File tree (Explorer) ---
        self.file_tree = QTreeView()
        self.file_tree.setHeaderHidden(False)
        self.file_tree.setUniformRowHeights(True)
        self.file_tree.setAlternatingRowColors(True)
        self.file_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.file_tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.file_tree.setAnimated(True)
        self._file_tree_model = FileTreeModel()
        self.file_tree.setModel(self._file_tree_model)
        self.file_tree.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.file_tree.selectionModel().selectionChanged.connect(self._on_file_selected)

        self._dock_files = QDockWidget("Explorateur de fichiers", self)
        # Requis par QMainWindow.saveState() pour sauver/restaurer la disposition
        self._dock_files.setObjectName("dock_files")
        self._dock_files.setWidget(self.file_tree)
        self._dock_files.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
            | Qt.DockWidgetArea.TopDockWidgetArea
        )
        self._dock_files.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._dock_files)

        # --- Right dock: Impact panel ---
        from noregress.ui.widgets.impact_panel import ImpactPanel

        self.impact_panel = ImpactPanel()
        self.impact_panel.item_activated.connect(self._on_impact_item_activated)

        self._dock_impact = QDockWidget("Analyse d'impact", self)
        # Requis par QMainWindow.saveState() pour sauver/restaurer la disposition
        self._dock_impact.setObjectName("dock_impact")
        self._dock_impact.setWidget(self.impact_panel)
        self._dock_impact.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
            | Qt.DockWidgetArea.TopDockWidgetArea
        )
        self._dock_impact.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._dock_impact)

        # --- Set dock proportions ---
        self.resizeDocks(
            [self._dock_files, self._dock_impact],
            [280, 350],
            Qt.Orientation.Horizontal,
        )

        # Allow nested dock stacking (tabify)
        self.setDockNestingEnabled(True)

        # --- View menu actions to toggle dock visibility ---
        self._dock_files.toggleViewAction().setText("Explorateur de fichiers")
        self._dock_impact.toggleViewAction().setText("Analyse d'impact")
        # These are added to the View menu in _build_menu_bar, but since
        # the docks are created after the menu, we add them now:
        self.view_menu.addAction(self._dock_files.toggleViewAction())
        self.view_menu.addAction(self._dock_impact.toggleViewAction())

    # --- Status bar ----------------------------------------------------------

    def _build_status_bar(self) -> None:
        """Build the status bar with file counts and progress bar."""
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)

        self.status_label = QLabel("Ready")
        self.status_bar.addWidget(self.status_label, 1)

        self.counts_label = QLabel("")
        self.status_bar.addPermanentWidget(self.counts_label)

        # Progress bar (hidden by default, shown during diff/analysis)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximumHeight(16)
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setVisible(False)
        self.status_bar.addPermanentWidget(self.progress_bar)

    # --- Theme ----------------------------------------------------------------

    def _apply_theme(self) -> None:
        """Apply a professional dark or light stylesheet."""
        if self.settings.theme == "dark":
            self.setStyleSheet("""
                QMainWindow { background-color: #1e1e1e; }
                QWidget { color: #d4d4d4; }
                QTreeView { background-color: #252526; border: none; }
                QPlainTextEdit { background-color: #1e1e1e; border: 1px solid #3c3c3c; }
                QListWidget { background-color: #252526; border: none; }
                QToolBar { background-color: #2d2d30; border: none; spacing: 4px; padding: 4px; }
                QToolBar QToolButton { padding: 4px 8px; border-radius: 3px; }
                QToolBar QToolButton:hover { background-color: #3c3c3c; }
                QStatusBar { background-color: #007acc; color: white; }
                QLabel { color: #d4d4d4; }
                QMenu { background-color: #252526; border: 1px solid #3c3c3c; padding: 4px; }
                QMenu::item { padding: 6px 24px; border-radius: 3px; }
                QMenu::item:selected { background-color: #3784cc; }
                QMenu::separator { height: 1px; background: #3c3c3c; margin: 4px 8px; }
                QProgressBar { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 2px; }
                QProgressBar::chunk { background-color: #007acc; border-radius: 2px; }
                QGroupBox { border: 1px solid #3c3c3c; border-radius: 4px; margin-top: 8px; padding-top: 8px; }
                QGroupBox::title { color: #888; }
                QRadioButton { padding: 2px; }
                QRadioButton::indicator { width: 14px; height: 14px; }
                QRadioButton::indicator:checked { background-color: #007acc; border-radius: 7px; }
                QCheckBox { spacing: 6px; }
                QCheckBox::indicator { width: 14px; height: 14px; border-radius: 2px; }
                QCheckBox::indicator:checked { background-color: #007acc; border: 1px solid #007acc; }
                QComboBox { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 4px 8px; }
                QComboBox:hover { border-color: #007acc; }
                QComboBox::drop-down { border: none; width: 20px; }
                QLineEdit { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 4px 8px; }
                QLineEdit:focus { border-color: #007acc; }
                QSpinBox, QDoubleSpinBox { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 2px 4px; }
                QPushButton { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 6px 16px; }
                QPushButton:hover { background-color: #3c3c3c; border-color: #007acc; }
                QPushButton:pressed { background-color: #007acc; }
                QPushButton:disabled { color: #555; border-color: #333; }

                /* Dock widgets — professional IDE look */
                QDockWidget {
                    titlebar-close-icon: none;
                    titlebar-normal-icon: none;
                }
                QDockWidget::title {
                    background-color: #2d2d30;
                    border: none;
                    border-bottom: 1px solid #3c3c3c;
                    padding: 6px 12px;
                    font-weight: bold;
                    font-size: 12px;
                    color: #aaa;
                }
                QDockWidget::title:hover {
                    background-color: #333333;
                    color: #d4d4d4;
                }
                QDockWidget::close-button, QDockWidget::float-button {
                    border: none;
                    padding: 2px;
                    border-radius: 3px;
                }
                QDockWidget::close-button:hover, QDockWidget::float-button:hover {
                    background-color: #3c3c3c;
                }

                /* Scroll bars — professional IDE look */
                QScrollBar:vertical {
                    background: #1e1e1e;
                    width: 12px;
                    margin: 0;
                    border: none;
                }
                QScrollBar::handle:vertical {
                    background: #424242;
                    min-height: 30px;
                    border-radius: 4px;
                    margin: 2px;
                }
                QScrollBar::handle:vertical:hover {
                    background: #4f4f4f;
                }
                QScrollBar::handle:vertical:pressed {
                    background: #007acc;
                }
                QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                    height: 0;
                    background: none;
                    border: none;
                }
                QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                    background: none;
                }

                QScrollBar:horizontal {
                    background: #1e1e1e;
                    height: 12px;
                    margin: 0;
                    border: none;
                }
                QScrollBar::handle:horizontal {
                    background: #424242;
                    min-width: 30px;
                    border-radius: 4px;
                    margin: 2px;
                }
                QScrollBar::handle:horizontal:hover {
                    background: #4f4f4f;
                }
                QScrollBar::handle:horizontal:pressed {
                    background: #007acc;
                }
                QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                    width: 0;
                    background: none;
                    border: none;
                }
                QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
                    background: none;
                }

                /* ScrollArea for docked widgets */
                QScrollArea { border: none; background-color: transparent; }
            """)
        else:
            self.setStyleSheet("")

    def _set_theme(self, theme: str) -> None:
        """Switch the application theme."""
        self.settings.theme = theme
        self.settings.save()
        self._apply_theme()

    # --- Layout persistence ---------------------------------------------------

    def _restore_layout(self) -> None:
        """Restore window geometry and dock layout from saved settings."""
        if self.settings.window_geometry:
            from PySide6.QtCore import QByteArray

            self.restoreGeometry(QByteArray.fromBase64(
                self.settings.window_geometry.encode("ascii")
            ))
        if self.settings.dock_layout:
            from PySide6.QtCore import QByteArray

            self.restoreState(QByteArray.fromBase64(
                self.settings.dock_layout.encode("ascii")
            ))

    def _save_layout(self) -> None:
        """Save window geometry and dock layout to settings."""
        self.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        self.settings.dock_layout = bytes(self.saveState().toBase64()).decode("ascii")
        self.settings.save()

    # --- Action state management ---------------------------------------------

    def _update_action_states(self) -> None:
        """Enable/disable actions based on current source state.

        Run Diff is always enabled so the user gets a helpful message if
        they click it without having selected a source. The export and
        analyze actions require a completed diff.
        """
        self.action_run_diff.setEnabled(True)
        self.action_analyze_impact.setEnabled(self._diff_result is not None)
        self.action_export_html.setEnabled(self._diff_result is not None)
        self.action_export_md.setEnabled(self._diff_result is not None)

    # --- Source selection: Git ------------------------------------------------

    def _on_open_repo(self) -> None:
        """Open a Git repository and select two refs to compare."""
        repo_path = QFileDialog.getExistingDirectory(
            self, "Select Git Repository", self.settings.last_repo_path
        )
        if not repo_path:
            return

        # Validate it's a Git repo
        if not GitAdapter.is_git_repo(repo_path):
            QMessageBox.warning(
                self,
                "Not a Git Repository",
                f"The selected directory is not a Git repository:\n{repo_path}",
            )
            return

        self.settings.last_repo_path = repo_path
        self.settings.save()

        try:
            self._git_adapter = GitAdapter(repo_path)
        except Exception as exc:
            QMessageBox.critical(
                self, "Error Opening Repository", f"Failed to open repository:\n{exc}"
            )
            return

        # Show the ref selector dialog
        dialog = RefSelectorDialog(self._git_adapter, self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return

        self._ref_a = dialog.selected_ref_a
        self._ref_b = dialog.selected_ref_b
        self._source_type = "git"
        self._fs_adapter = None  # Clear any previous folder source

        # Update UI
        self.source_label.setText(
            f"Repository: {repo_path}\n"
            f"Source A (old): {self._ref_a}\n"
            f"Source B (new): {self._ref_b}\n"
            f"Click 'Run Diff' to compare."
        )
        self.status_label.setText(
            f"Repository ready — {self._ref_a} → {self._ref_b}"
        )
        self._update_action_states()

    # --- Source selection: Folders --------------------------------------------

    def _on_open_folders(self) -> None:
        """Open two folders for comparison."""
        folder_a = QFileDialog.getExistingDirectory(
            self, "Select Folder A (old version)", self.settings.last_folder_a
        )
        if not folder_a:
            return
        folder_b = QFileDialog.getExistingDirectory(
            self, "Select Folder B (new version)", self.settings.last_folder_b
        )
        if not folder_b:
            return

        self.settings.last_folder_a = folder_a
        self.settings.last_folder_b = folder_b
        self.settings.save()

        self._fs_adapter = FSAdapter(
            folder_a, folder_b, ignore_patterns=self.settings.ignore_patterns
        )
        self._source_type = "folder"
        self._ref_a = None
        self._ref_b = None
        self._git_adapter = None  # Clear any previous Git source

        self.source_label.setText(
            f"Folder A (old): {folder_a}\n"
            f"Folder B (new): {folder_b}\n"
            f"Click 'Run Diff' to compare."
        )
        self.status_label.setText("Two folders selected — ready to diff")
        self._update_action_states()

    # --- Source selection: ZIP archives ---------------------------------------

    def _on_open_zips(self) -> None:
        """Open two ZIP archives for comparison."""
        from noregress.core.zipfs import ZipAdapter

        zip_a, _ = QFileDialog.getOpenFileName(
            self,
            "Select ZIP Archive A (old version)",
            "",
            "ZIP archives (*.zip);;All files (*.*)",
        )
        if not zip_a:
            return
        zip_b, _ = QFileDialog.getOpenFileName(
            self,
            "Select ZIP Archive B (new version)",
            "",
            "ZIP archives (*.zip);;All files (*.*)",
        )
        if not zip_b:
            return

        # Validate they are valid ZIP files
        import zipfile

        for label, path in [("A", zip_a), ("B", zip_b)]:
            if not zipfile.is_zipfile(path):
                QMessageBox.warning(
                    self,
                    "Invalid ZIP File",
                    f"The selected file is not a valid ZIP archive:\n{path}",
                )
                return

        if self._zip_adapter is not None:
            self._zip_adapter.close()
        self._zip_adapter = ZipAdapter(
            zip_a, zip_b, ignore_patterns=self.settings.ignore_patterns
        )
        self._source_type = "zip"
        self._ref_a = None
        self._ref_b = None
        self._git_adapter = None
        self._fs_adapter = None

        # Show zip file names (short)
        from pathlib import Path

        name_a = Path(zip_a).name
        name_b = Path(zip_b).name
        self.source_label.setText(
            f"Archive A (old): {name_a}\n"
            f"Archive B (new): {name_b}\n"
            f"Click 'Run Diff' to compare."
        )
        self.status_label.setText("Two ZIP archives selected — ready to diff")
        self._update_action_states()

    # --- Run diff -------------------------------------------------------------

    def _on_run_diff(self) -> None:
        """Launch the diff worker in a background thread."""
        if self._source_type is None:
            QMessageBox.information(
                self,
                "No Source Selected",
                "Please open a Git repository (File → Open Git Repository)\n"
                "or two folders (File → Open Folders for Comparison)\n"
                "or two ZIP archives (File → Open ZIP Archives)\n"
                "before running a diff.",
            )
            return

        if self._source_type == "git":
            if not self._git_adapter or not self._ref_a or not self._ref_b:
                QMessageBox.warning(
                    self,
                    "Incomplete Selection",
                    "Refs are not fully selected. Please reopen the repository\n"
                    "and select both Source A and Source B refs.",
                )
                return
            worker = DiffWorker(
                source_type="git",
                ref_a=self._ref_a,
                ref_b=self._ref_b,
                git_adapter=self._git_adapter,
                parent=self,
            )
        elif self._source_type == "folder":
            if not self._fs_adapter:
                QMessageBox.warning(
                    self,
                    "No Folders Selected",
                    "Please select two folders to compare.",
                )
                return
            worker = DiffWorker(
                source_type="folder",
                fs_adapter=self._fs_adapter,
                parent=self,
            )
        elif self._source_type == "zip":
            if not self._zip_adapter:
                QMessageBox.warning(
                    self,
                    "No ZIP Archives Selected",
                    "Please select two ZIP archives to compare.",
                )
                return
            worker = DiffWorker(
                source_type="zip",
                zip_adapter=self._zip_adapter,
                parent=self,
            )
        else:
            return

        # Connect signals
        worker.progress.connect(self._on_diff_progress)
        worker.finished_diff.connect(self._on_diff_finished)
        worker.error.connect(self._on_diff_error)
        # Free the QThread once its run() has ended (covers cancel/error paths)
        worker.finished.connect(self._release_diff_worker)

        # Disable run action while working
        self.action_run_diff.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)  # Indeterminate until we know total
        self.status_label.setText("Running diff…")

        self._diff_worker = worker
        worker.start()

    def _on_diff_progress(self, current: int, total: int, message: str) -> None:
        """Update the progress bar and status during diff computation."""
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(current)
        else:
            self.progress_bar.setRange(0, 0)  # Indeterminate
        self.status_label.setText(message)

    def _on_diff_finished(self, result: DiffResult) -> None:
        """Handle a completed diff — populate the file tree and update UI."""
        self._diff_result = result
        self._diff_worker = None

        # A new diff invalidates any previous impact analysis
        self._impact_report = None
        self.impact_panel.clear()

        self.progress_bar.setVisible(False)
        self.action_run_diff.setEnabled(True)

        # Populate the file tree model
        self._file_tree_model.set_diff_result(result)
        self.file_tree.expandToDepth(0)

        # Update status bar with counts
        summary = result.summary
        parts = []
        for status, count in summary.items():
            parts.append(f"{status}: {count}")
        self.counts_label.setText("  |  ".join(parts) if parts else "")

        total_files = len(result.file_diffs)
        self.status_label.setText(
            f"Diff complete — {total_files} file(s) changed"
        )

        self._update_action_states()

    def _release_diff_worker(self) -> None:
        """Schedule the finished diff QThread for deletion (leak prevention)."""
        worker = self.sender()
        if worker is self._diff_worker:
            self._diff_worker = None
        if worker is not None:
            worker.deleteLater()

    def _release_impact_worker(self) -> None:
        """Schedule the finished impact QThread for deletion (leak prevention)."""
        worker = self.sender()
        if worker is self._impact_worker:
            self._impact_worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_diff_error(self, error_msg: str) -> None:
        """Handle a diff error."""
        self._diff_worker = None
        self.progress_bar.setVisible(False)
        self.action_run_diff.setEnabled(True)
        self.status_label.setText("Diff failed")
        QMessageBox.critical(
            self, "Diff Error", f"An error occurred during diff:\n\n{error_msg}"
        )
        self._update_action_states()

    # --- File selection -------------------------------------------------------

    def _on_file_selected(self, *args) -> None:
        """Display the selected file's diff in the split view."""
        indexes = self.file_tree.selectionModel().selectedIndexes()
        if not indexes:
            return

        # Use the first column index
        index = indexes[0]
        file_diff = self._file_tree_model.get_file_diff(index)
        if file_diff is None:
            return

        self._display_file_diff(file_diff)

    def _display_file_diff(self, file_diff: FileDiff) -> None:
        """Show the old and new content of a file in the diff view.

        Fetches the full file content from the source adapter (Git or FS)
        and passes it to the DiffView widget for side-by-side rendering.
        """
        # Fetch full content from the appropriate adapter
        old_content, new_content = self._fetch_file_content(file_diff)

        # Display in the diff view
        self.diff_view.display(file_diff, old_content, new_content)

        # Show symbol changes in the status bar
        if file_diff.symbol_changes:
            self.status_label.setText(
                f"{file_diff.path} — {len(file_diff.symbol_changes)} symbol change(s) detected"
            )
        else:
            self.status_label.setText(f"Viewing: {file_diff.path}")

    def _fetch_file_content(self, file_diff: FileDiff) -> tuple[str, str]:
        """Retrieve the old and new content of a file from the source adapter.

        Returns ("", "") if the content cannot be fetched (e.g. binary, missing).
        """
        path = file_diff.path
        old_path = file_diff.old_path or path

        old_content = ""
        new_content = ""

        try:
            if self._source_type == "git" and self._git_adapter:
                old_content = self._git_adapter.get_file_content(self._ref_a, old_path) or ""
                new_content = self._git_adapter.get_file_content(self._ref_b, path) or ""
            elif self._source_type == "folder" and self._fs_adapter:
                old_content = self._fs_adapter.get_file_content("a", old_path) or ""
                new_content = self._fs_adapter.get_file_content("b", path) or ""
            elif self._source_type == "zip" and self._zip_adapter:
                old_content = self._zip_adapter.get_file_content("a", old_path) or ""
                new_content = self._zip_adapter.get_file_content("b", path) or ""
        except Exception as exc:
            logger.warning("Failed to fetch content for %s: %s", path, exc)

        return old_content, new_content

    # --- Impact analysis ------------------------------------------------------

    def _on_chat(self) -> None:
        """Open the chat dialog to query the LLM directly."""
        from noregress.ui.widgets.chat_dialog import ChatDialog

        llm_provider = self._create_llm_provider()
        dialog = ChatDialog(
            llm_provider=llm_provider,
            diff_result=self._diff_result,
            impact_report=self._impact_report,
            parent=self,
        )
        dialog.exec()

    def _on_load_coverage(self) -> None:
        """Load a coverage report (coverage.py, LCOV, Cobertura) to cross with the diff.

        The trace is passed to the next impact analysis: modified symbols
        never executed during the user's tests are flagged and promoted.
        """
        from noregress.core.coverage import CoverageTrace

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Charger un rapport de couverture (coverage.py, LCOV, Cobertura)",
            "",
            "Rapport de couverture (*.json *.info *.xml);;Tous les fichiers (*)",
        )
        if not file_path:
            return

        try:
            self._coverage_trace = CoverageTrace.from_file(file_path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self,
                "Rapport de couverture invalide",
                f"Impossible de charger {file_path} :\n{exc}",
            )
            return

        n_files = len(self._coverage_trace.executed)
        self.status_label.setText(
            f"Trace de couverture chargée ({n_files} fichier(s)) — "
            "relancez l'analyse d'impact pour croiser avec le diff"
        )

    def _on_set_project_dir(self) -> None:
        """Choose the caller project for the dependency-upgrade scenario.

        References to changed symbols are then searched in this project
        instead of version B of the compared trees. Cancelling the dialog
        clears the setting (back to searching in version B).
        """
        folder = QFileDialog.getExistingDirectory(
            self, "Projet appelant (usages de la dépendance)", self._project_dir or ""
        )
        if not folder:
            self._project_dir = None
            self.status_label.setText(
                "Projet appelant retiré — usages cherchés dans la version B"
            )
            return
        self._project_dir = folder
        self.status_label.setText(
            f"Usages cherchés dans le projet appelant : {folder} — "
            "relancez l'analyse d'impact"
        )

    def _on_analyze_impact(self) -> None:
        """Launch the impact analysis worker (static + optional LLM)."""
        if self._diff_result is None:
            return

        # Determine whether to use LLM
        llm_provider = self._create_llm_provider()

        # Create a content provider so the analyzer can search the full codebase
        content_provider = self._create_content_provider()

        # Clear the impact panel immediately so the user sees something is happening
        self.impact_panel.clear()
        self.impact_panel.show_loading("Analyse en cours…")

        # Show the user what model/temperature will be used (or why LLM is off)
        llm_cfg = self.settings.llm
        if llm_provider is not None:
            self.status_label.setText(
                f"Analyse — {llm_cfg.provider}/{llm_cfg.model} "
                f"(temp={llm_cfg.temperature}, max_tokens={llm_cfg.max_tokens})"
            )
        else:
            self.status_label.setText(
                "Analyse — statique uniquement (pas de LLM configuré)"
            )

        from noregress.ui.workers.impact_worker import ImpactWorker

        worker = ImpactWorker(
            diff_result=self._diff_result,
            llm_provider=llm_provider,
            content_provider=content_provider,
            coverage_trace=self._coverage_trace,
            parent=self,
        )

        worker.progress.connect(self._on_impact_progress)
        worker.finished_analysis.connect(self._on_impact_finished)
        worker.error.connect(self._on_impact_error)
        worker.finished.connect(self._release_impact_worker)

        self.action_analyze_impact.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)

        self._impact_worker = worker
        worker.start()

    def _create_content_provider(self):
        """Create a ContentProvider for the current source.

        For Git mode: reads files at ref_b (the "new" version).
        For folder mode: reads files from folder_b (the "new" version).
        For zip mode: reads files from zip_b (the "new" version).

        This allows the impact analyzer to search the entire codebase
        for references to changed symbols — not just the modified files.
        """
        from noregress.core.content_provider import create_content_provider

        # Scénario dépendance : le projet appelant prime sur la version B
        if self._project_dir:
            return create_content_provider(
                source_type="folder",
                fs_dir=self._project_dir,
                ignore_patterns=self.settings.ignore_patterns,
            )
        if self._source_type == "git" and self._git_adapter and self._ref_b:
            return create_content_provider(
                source_type="git",
                git_adapter=self._git_adapter,
                ref=self._ref_b,
            )
        elif self._source_type == "folder" and self._fs_adapter:
            return create_content_provider(
                source_type="folder",
                fs_dir=str(self._fs_adapter.dir_b),
                ignore_patterns=self.settings.ignore_patterns,
            )
        elif self._source_type == "zip" and self._zip_adapter:
            return create_content_provider(
                source_type="zip",
                zip_path=str(self._zip_adapter.zip_b_path),
                ignore_patterns=self.settings.ignore_patterns,
            )
        return None

    def _create_llm_provider(self):
        """Create an LLM provider from settings, or None if disabled.

        The provider is optional — static analysis runs regardless.
        Shows a warning dialog if creation fails so the user understands
        why temperature and other LLM parameters have no effect.
        """
        try:
            from noregress.llm.factory import create_provider

            return create_provider(self.settings.llm)
        except Exception as exc:
            logger.warning("LLM provider creation failed: %s", exc)
            QMessageBox.warning(
                self,
                "LLM Unavailable",
                f"Could not create the LLM provider:\n\n{exc}\n\n"
                f"Analysis will run in static-only mode.\n"
                f"Check Settings → LLM Provider to configure a valid model.",
            )
            return None

    def _on_impact_progress(self, current: int, total: int, message: str) -> None:
        """Update progress bar and impact panel during analysis."""
        if total > 0:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(current)
        else:
            self.progress_bar.setRange(0, 0)
        self.status_label.setText(message)
        # Also show the progress message inside the impact panel
        self.impact_panel.show_loading(message, current, total)

    def _on_impact_finished(self, report) -> None:
        """Display the impact analysis results."""
        self._impact_worker = None
        self._impact_report = report
        self.progress_bar.setVisible(False)
        self.action_analyze_impact.setEnabled(True)

        self.impact_panel.set_report(report)

        counts = report.counts
        total = sum(counts.values())

        # Display the global verdict prominently
        verdict = report.global_verdict
        llm_used = any(item.llm_reasoning for item in report.items)
        llm_suffix = ""
        if llm_used:
            llm_cfg = self.settings.llm
            llm_suffix = f" — LLM: {llm_cfg.provider}/{llm_cfg.model}"

        self.status_label.setText(
            f"VERDICT: {verdict.label} — {total} élément(s){llm_suffix}"
        )

        self._update_action_states()

    def _on_impact_error(self, error_msg: str) -> None:
        """Handle an impact analysis error."""
        self._impact_worker = None
        self.progress_bar.setVisible(False)
        self.action_analyze_impact.setEnabled(True)
        self.status_label.setText("Erreur d'analyse")
        self.impact_panel.clear()
        self.impact_panel.verdict_label.setText("ERREUR D'ANALYSE")
        self.impact_panel.verdict_label.setStyleSheet(
            "font-size: 18px; font-weight: bold; border-radius: 6px; "
            "background-color: #4a2d2d; color: #e44; "
            "border: 2px solid #e44; padding: 8px;"
        )
        self.impact_panel.header_label.setText(f"Erreur: {error_msg}")
        QMessageBox.critical(
            self, "Erreur d'analyse", f"Une erreur est survenue pendant l'analyse:\n\n{error_msg}"
        )

    def _on_impact_item_activated(self, file_path: str) -> None:
        """Navigate to the file in the tree when an impact item is double-clicked."""
        # Find the file in the tree model and select it
        model = self._file_tree_model
        root_index = model.index(0, 0)
        self._select_file_in_tree(file_path, root_index)

    def _select_file_in_tree(self, target_path: str, parent_index) -> bool:
        """Recursively search the tree and select the file matching target_path.

        Returns True if the file was found and selected.
        """
        model = self._file_tree_model
        for row in range(model.rowCount(parent_index)):
            index = model.index(row, 0, parent_index)
            file_diff = model.get_file_diff(index)
            if file_diff and file_diff.path == target_path:
                self.file_tree.setCurrentIndex(index)
                return True
            # Recurse into directory nodes
            if model.rowCount(index) > 0:
                if self._select_file_in_tree(target_path, index):
                    return True
        return False

    def _on_export_html(self) -> None:
        """Export the current diff and impact results as an HTML report."""
        if self._diff_result is None:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export HTML Report",
            "noregress_report.html",
            "HTML files (*.html);;All files (*.*)",
        )
        if not file_path:
            return

        try:
            from noregress.export.html_renderer import render_html

            html_content = render_html(self._diff_result, self._impact_report)
            Path(file_path).write_text(html_content, encoding="utf-8")
            self.status_label.setText(f"HTML report exported: {file_path}")
        except Exception as exc:
            QMessageBox.critical(
                self, "Export Error", f"Failed to export HTML:\n\n{exc}"
            )

    def _on_export_markdown(self) -> None:
        """Export the current diff and impact results as a Markdown report."""
        if self._diff_result is None:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Markdown Report",
            "noregress_report.md",
            "Markdown files (*.md);;All files (*.*)",
        )
        if not file_path:
            return

        try:
            from noregress.export.html_renderer import render_markdown

            md_content = render_markdown(self._diff_result, self._impact_report)
            Path(file_path).write_text(md_content, encoding="utf-8")
            self.status_label.setText(f"Markdown report exported: {file_path}")
        except Exception as exc:
            QMessageBox.critical(
                self, "Export Error", f"Failed to export Markdown:\n\n{exc}"
            )

    def _on_settings(self) -> None:
        """Open the settings dialog and apply changes."""
        from noregress.ui.widgets.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._apply_theme()
            llm = self.settings.llm
            self.status_label.setText(
                f"Settings saved — {llm.provider}/{llm.model} "
                f"(temp={llm.temperature}, max_tokens={llm.max_tokens})"
            )

    def _on_about(self) -> None:
        """Show the About dialog."""
        from noregress import __version__

        QMessageBox.about(
            self,
            "About noregress",
            f"<h3>noregress {__version__}</h3>"
            "<p>Non-regression analysis tool for source code.</p>"
            "<p>Compare two versions of a codebase (Git refs or folders), "
            "visualize differences, and detect potential side effects with "
            "AI-powered impact analysis.</p>",
        )

    # --- Cleanup -------------------------------------------------------------

    def closeEvent(self, event) -> None:
        """Persist settings, save layout, and clean up workers on close."""
        # Cancel any running diff worker
        if self._diff_worker is not None and self._diff_worker.isRunning():
            self._diff_worker.cancel()
            self._diff_worker.quit()
            self._diff_worker.wait(3000)

        # Cancel any running impact worker
        if self._impact_worker is not None and self._impact_worker.isRunning():
            self._impact_worker.cancel()
            self._impact_worker.quit()
            self._impact_worker.wait(3000)

        # Close Git adapter if open
        if self._git_adapter is not None:
            self._git_adapter.close()

        # Close ZIP adapter if open
        if self._zip_adapter is not None:
            self._zip_adapter.close()

        # Save window geometry and dock layout
        self._save_layout()
        self.settings.save()
        super().closeEvent(event)
