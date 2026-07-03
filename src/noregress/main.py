"""Application entry point — bootstraps the QApplication and shows the main window."""

import sys

from PySide6.QtWidgets import QApplication

from noregress.config.settings import Settings
from noregress.ui.main_window import MainWindow


def main() -> int:
    """Launch the noregress desktop application."""
    app = QApplication(sys.argv)
    app.setApplicationName("noregress")
    app.setOrganizationName("noregress")

    # Load persisted settings (or defaults on first run)
    settings = Settings.load()

    window = MainWindow(settings)
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
