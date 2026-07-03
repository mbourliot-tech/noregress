"""File tree model — displays diff results in a QTreeView.

Builds a hierarchical tree from a DiffResult, grouping files by directory.
Each item shows the file path with a status icon/color (added, modified,
deleted, renamed). Clicking a file emits a signal so the diff view can
display the corresponding content.
"""

from __future__ import annotations

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QFont

from noregress.core.diff.models import DiffResult, FileDiff, FileStatus

# Status display configuration: (label, color, prefix)
_STATUS_CONFIG: dict[FileStatus, tuple[str, str, str]] = {
    FileStatus.ADDED: ("Added", "#4a9", "+"),
    FileStatus.MODIFIED: ("Modified", "#e80", "M"),
    FileStatus.DELETED: ("Deleted", "#e44", "-"),
    FileStatus.RENAMED: ("Renamed", "#49c", "R"),
    FileStatus.UNCHANGED: ("Unchanged", "#888", " "),
}


class FileTreeNode:
    """A node in the file tree (either a directory or a file)."""

    def __init__(
        self,
        name: str,
        parent: FileTreeNode | None = None,
        file_diff: FileDiff | None = None,
    ) -> None:
        self.name = name
        self.parent = parent
        self.file_diff = file_diff
        self.children: list[FileTreeNode] = []
        self._row = 0

    @property
    def is_dir(self) -> bool:
        """True if this node represents a directory (has children)."""
        return self.file_diff is None

    @property
    def is_file(self) -> bool:
        """True if this node represents a file (has a FileDiff)."""
        return self.file_diff is not None

    def child(self, row: int) -> FileTreeNode | None:
        """Return the child at the given row, or None."""
        if 0 <= row < len(self.children):
            return self.children[row]
        return None

    def child_count(self) -> int:
        """Return the number of children."""
        return len(self.children)

    def row(self) -> int:
        """Return this node's row index within its parent."""
        return self._row

    def append_child(self, child: FileTreeNode) -> None:
        """Append a child node and set its row index."""
        child._row = len(self.children)
        self.children.append(child)


class FileTreeModel(QAbstractItemModel):
    """Custom item model for displaying diff file results in a tree.

    Columns:
        0: File/directory name (with status prefix)
        1: Status (Added/Modified/Deleted/Renamed)
    """

    # Signal emitted when a file node is selected (carries the FileDiff)
    file_selected = Signal(object)  # FileDiff

    ROLE_FILE_DIFF = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._root = FileTreeNode("root")

    # --- Model population -----------------------------------------------------

    def set_diff_result(self, result: DiffResult) -> None:
        """Rebuild the tree from a DiffResult."""
        self.beginResetModel()
        self._root = FileTreeNode("root")

        # Build directory hierarchy
        for fd in result.file_diffs:
            self._insert_file(fd)

        self.endResetModel()

    def _insert_file(self, fd: FileDiff) -> None:
        """Insert a FileDiff into the tree, creating directory nodes as needed."""
        parts = fd.path.split("/")
        current = self._root

        # Traverse/create directory nodes
        for i, part in enumerate(parts[:-1]):
            child = self._find_child(current, part)
            if child is None:
                child = FileTreeNode(part, parent=current)
                current.append_child(child)
            current = child

        # Create the file leaf node
        filename = parts[-1]
        file_node = FileTreeNode(filename, parent=current, file_diff=fd)
        current.append_child(file_node)

    @staticmethod
    def _find_child(parent: FileTreeNode, name: str) -> FileTreeNode | None:
        """Find a child node by name (case-sensitive)."""
        for child in parent.children:
            if child.name == name:
                return child
        return None

    # --- QAbstractItemModel interface ----------------------------------------

    def index(self, row: int, column: int, parent: QModelIndex = QModelIndex()) -> QModelIndex:
        """Return the index of the item at (row, column) under parent."""
        if not self.hasIndex(row, column, parent):
            return QModelIndex()

        parent_node = parent.internalPointer() if parent.isValid() else self._root
        child_node = parent_node.child(row) if parent_node else None

        if child_node is not None:
            return self.createIndex(row, column, child_node)
        return QModelIndex()

    def parent(self, index: QModelIndex) -> QModelIndex:
        """Return the parent index of the item at ``index``."""
        if not index.isValid():
            return QModelIndex()

        child_node = index.internalPointer()
        parent_node = child_node.parent if child_node else None

        if parent_node is None or parent_node == self._root:
            return QModelIndex()

        return self.createIndex(parent_node.row(), 0, parent_node)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """Return the number of rows under parent."""
        if parent.column() > 0:
            return 0
        node = parent.internalPointer() if parent.isValid() else self._root
        return node.child_count() if node else 0

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        """Return the number of columns (always 2: name + status)."""
        return 2

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        """Return data for the given index and role."""
        if not index.isValid():
            return None

        node: FileTreeNode = index.internalPointer()
        column = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                # Show name with status prefix for files
                if node.is_file:
                    _, _, prefix = _STATUS_CONFIG.get(
                        node.file_diff.status, ("", "", " ")
                    )
                    return f"[{prefix}] {node.name}"
                return node.name
            elif column == 1:
                if node.is_file:
                    label, _, _ = _STATUS_CONFIG.get(
                        node.file_diff.status, ("", "", "")
                    )
                    return label
                return ""

        elif role == Qt.ItemDataRole.ForegroundRole:
            if node.is_file:
                _, color, _ = _STATUS_CONFIG.get(
                    node.file_diff.status, ("", "#888", "")
                )
                return QColor(color)

        elif role == Qt.ItemDataRole.FontRole:
            if node.is_file and column == 0:
                font = QFont()
                font.setFamily("Consolas, Monaco, monospace")
                return font

        elif role == self.ROLE_FILE_DIFF:
            if node.is_file:
                return node.file_diff

        return None

    def headerData(
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ):
        """Return header data for the model."""
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return ["File", "Status"][section] if section < 2 else ""
        return None

    # --- Helpers --------------------------------------------------------------

    def get_file_diff(self, index: QModelIndex) -> FileDiff | None:
        """Return the FileDiff associated with the given index, or None."""
        if not index.isValid():
            return None
        node: FileTreeNode = index.internalPointer()
        return node.file_diff if node and node.is_file else None
