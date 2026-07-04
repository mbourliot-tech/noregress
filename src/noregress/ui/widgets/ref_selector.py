"""Git ref selector dialog — pick two refs (branches/tags/commits) to compare.

Presents a grouped tree of all refs in the repository. The user selects
a ref in the tree, then clicks "Set as A (old)" or "Set as B (new)" to
assign it. The dialog returns the two selected ref strings.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from noregress.core.git import GitAdapter
from noregress.ui import theme


class RefSelectorDialog(QDialog):
    """Modal dialog for selecting two Git refs to compare.

    Usage::

        dialog = RefSelectorDialog(adapter, parent)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            ref_a, ref_b = dialog.selected_ref_a, dialog.selected_ref_b
    """

    def __init__(self, adapter: GitAdapter, parent=None) -> None:
        super().__init__(parent)
        self.adapter = adapter
        self.selected_ref_a: str | None = None
        self.selected_ref_b: str | None = None

        self.setWindowTitle("Select Git Refs to Compare")
        self.resize(700, 500)

        self._build_ui()
        self._load_refs()

    # --- UI construction ------------------------------------------------------

    def _build_ui(self) -> None:
        """Build the dialog layout: ref tree + assign buttons + selection display."""
        layout = QVBoxLayout(self)

        # Header label — clear instructions
        header = QLabel(
            "1. Click a ref in the tree below\n"
            "2. Click \"Set as A\" (old version) or \"Set as B\" (new version)\n"
            "3. Repeat to select the other ref, then click OK"
        )
        header.setStyleSheet("padding: 8px; font-size: 13px;")
        layout.addWidget(header)

        # Ref tree (grouped: branches, tags, commits)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Ref", "Detail"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAlternatingRowColors(True)
        # Double-click also assigns to A (convenience)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self.tree, 1)

        # --- Assign buttons (prominent, centered) ---
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self.btn_set_a = QPushButton("←  Set as A (old)")
        self.btn_set_a.setFixedHeight(36)
        self.btn_set_a.setMinimumWidth(160)
        self.btn_set_a.setStyleSheet(
            f"QPushButton {{ font-size: 13px; font-weight: bold; "
            f"background-color: {theme.color('refsel.a_bg')}; color: {theme.color('refsel.a_fg')}; "
            f"border: 1px solid {theme.color('refsel.a_fg')}; border-radius: 4px; }}"
            f"QPushButton:hover {{ background-color: {theme.color('refsel.a_hover')}; }}"
            f"QPushButton:disabled {{ color: {theme.color('refsel.disabled_fg')}; "
            f"border-color: {theme.color('refsel.disabled_border')}; }}"
        )
        self.btn_set_a.clicked.connect(lambda: self._assign_ref("a"))
        self.btn_set_a.setEnabled(False)
        btn_layout.addWidget(self.btn_set_a)

        self.btn_set_b = QPushButton("Set as B (new)  →")
        self.btn_set_b.setFixedHeight(36)
        self.btn_set_b.setMinimumWidth(160)
        self.btn_set_b.setStyleSheet(
            f"QPushButton {{ font-size: 13px; font-weight: bold; "
            f"background-color: {theme.color('refsel.b_bg')}; color: {theme.color('refsel.b_fg')}; "
            f"border: 1px solid {theme.color('refsel.b_fg')}; border-radius: 4px; }}"
            f"QPushButton:hover {{ background-color: {theme.color('refsel.b_hover')}; }}"
            f"QPushButton:disabled {{ color: {theme.color('refsel.disabled_fg')}; "
            f"border-color: {theme.color('refsel.disabled_border')}; }}"
        )
        self.btn_set_b.clicked.connect(lambda: self._assign_ref("b"))
        self.btn_set_b.setEnabled(False)
        btn_layout.addWidget(self.btn_set_b)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        # Enable/disable assign buttons based on tree selection
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)

        # --- Selection display ---
        sel_group = QGroupBox("Selected Refs")
        sel_layout = QHBoxLayout(sel_group)

        # Source A
        col_a = QVBoxLayout()
        col_a.addWidget(QLabel("Source A (old version):"))
        self.label_a = QLabel("— not selected —")
        self.label_a.setStyleSheet(
            f"color: {theme.color('refsel.muted')}; font-style: italic; padding: 4px;"
        )
        col_a.addWidget(self.label_a)
        sel_layout.addLayout(col_a)

        # Source B
        col_b = QVBoxLayout()
        col_b.addWidget(QLabel("Source B (new version):"))
        self.label_b = QLabel("— not selected —")
        self.label_b.setStyleSheet(
            f"color: {theme.color('refsel.muted')}; font-style: italic; padding: 4px;"
        )
        col_b.addWidget(self.label_b)
        sel_layout.addLayout(col_b)

        layout.addWidget(sel_group)

        # OK / Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        self._ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        layout.addWidget(buttons)

    # --- Ref loading ----------------------------------------------------------

    def _load_refs(self) -> None:
        """Populate the tree with branches, tags, and recent commits."""
        try:
            refs = self.adapter.list_refs()
        except Exception as exc:
            error_label = QLabel(f"Error loading refs: {exc}")
            layout = self.layout()
            layout.insertWidget(1, error_label)
            return

        # Branches group
        branches_item = QTreeWidgetItem(self.tree, ["Branches", f"{len(refs['branches'])} refs"])
        branches_item.setExpanded(True)
        for name in refs["branches"]:
            item = QTreeWidgetItem(branches_item, [name, "branch"])
            item.setData(0, Qt.ItemDataRole.UserRole, name)

        # Tags group
        tags_item = QTreeWidgetItem(self.tree, ["Tags", f"{len(refs['tags'])} refs"])
        tags_item.setExpanded(True)
        for name in refs["tags"]:
            item = QTreeWidgetItem(tags_item, [name, "tag"])
            item.setData(0, Qt.ItemDataRole.UserRole, name)

        # Recent commits group
        commits_item = QTreeWidgetItem(
            self.tree, ["Recent Commits", f"{len(refs['commits'])} commits"]
        )
        for entry in refs["commits"]:
            # entry is "abc12345  Summary message"
            parts = entry.split("  ", 1)
            short_hash = parts[0]
            summary = parts[1] if len(parts) > 1 else ""
            item = QTreeWidgetItem(commits_item, [short_hash, summary])
            item.setData(0, Qt.ItemDataRole.UserRole, short_hash)

    # --- Selection handling ---------------------------------------------------

    def _on_tree_selection_changed(self) -> None:
        """Enable/disable assign buttons when a ref is selected in the tree."""
        has_valid_selection = self._get_selected_ref_name() is not None
        self.btn_set_a.setEnabled(has_valid_selection)
        self.btn_set_b.setEnabled(has_valid_selection)

    def _get_selected_ref_name(self) -> str | None:
        """Extract the ref name from the currently selected tree item.

        Returns None if no item is selected or a group header is selected.
        """
        item = self.tree.currentItem()
        if item is None or item.parent() is None:
            return None  # Top-level group item (Branches/Tags/Commits)

        # Use stored UserRole data if available, otherwise use text
        ref_name = item.data(0, Qt.ItemDataRole.UserRole)
        if ref_name is None:
            ref_name = item.text(0)
        return ref_name

    def _on_double_click(self, item: QTreeWidgetItem, _column: int) -> None:
        """Double-click convenience: assign to A if A is empty, else to B."""
        if item.parent() is None:
            return  # Group header — ignore

        if self.selected_ref_a is None:
            self._assign_ref("a")
        else:
            self._assign_ref("b")

    def _assign_ref(self, slot: str) -> None:
        """Assign the currently selected tree item to ref A or B.

        Args:
            slot: "a" or "b" — which ref to set.
        """
        ref_name = self._get_selected_ref_name()
        if ref_name is None:
            return

        if slot == "a":
            self.selected_ref_a = ref_name
            self.label_a.setText(ref_name)
            self.label_a.setStyleSheet(
                f"color: {theme.color('refsel.a_fg')}; font-weight: bold; padding: 4px;"
            )
        else:
            self.selected_ref_b = ref_name
            self.label_b.setText(ref_name)
            self.label_b.setStyleSheet(
                f"color: {theme.color('refsel.b_fg')}; font-weight: bold; padding: 4px;"
            )

        # Enable OK if both refs are selected
        if self.selected_ref_a and self.selected_ref_b:
            self._ok_button.setEnabled(True)

    def _on_accept(self) -> None:
        """Validate selection and accept the dialog."""
        if not self.selected_ref_a or not self.selected_ref_b:
            return
        if self.selected_ref_a == self.selected_ref_b:
            QMessageBox.warning(
                self,
                "Same Ref",
                "Both refs are identical. The diff will show no changes.",
            )
        self.accept()
