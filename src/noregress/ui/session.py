"""Session d'analyse — l'état source/résultats extrait de la MainWindow.

Porte tout ce que la fenêtre principale n'a pas besoin de savoir faire
elle-même : quelle source est ouverte (Git, dossiers, ZIP), les résultats
en cours (diff, impact, trace de couverture), la validation avant diff,
la fabrique du ContentProvider et le nettoyage des adapters.

Volontairement SANS import Qt : la logique de session se teste en
unitaire, la MainWindow ne garde que les dialogues et le câblage des
signaux.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from noregress.core.fs import FSAdapter
from noregress.core.git import GitAdapter

if TYPE_CHECKING:
    from noregress.config.settings import Settings
    from noregress.core.diff.models import DiffResult

logger = logging.getLogger(__name__)


class SourceSession:
    """État d'une session de comparaison : source ouverte + résultats."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.source_type: str | None = None  # "git" | "folder" | "zip"
        self.git_adapter: GitAdapter | None = None
        self.fs_adapter: FSAdapter | None = None
        self.zip_adapter = None  # ZipAdapter
        self.ref_a: str | None = None
        self.ref_b: str | None = None
        # Scénario dépendance : projet appelant où chercher les usages
        # (les deux sources comparées étant les versions de la dépendance)
        self.project_dir: str | None = None
        # Résultats en cours
        self.diff_result: DiffResult | None = None
        self.impact_report = None  # ImpactReport
        self.coverage_trace = None  # CoverageTrace

    # --- Sélection de la source ------------------------------------------------

    def set_git_source(self, adapter: GitAdapter, ref_a: str, ref_b: str) -> None:
        """Bascule sur une source Git (adapter déjà construit, refs choisies)."""
        self._close_adapters()
        self.git_adapter = adapter
        self.ref_a = ref_a
        self.ref_b = ref_b
        self.source_type = "git"

    def set_folder_source(self, folder_a: str, folder_b: str) -> None:
        """Bascule sur une comparaison de deux dossiers."""
        self._close_adapters()
        self.fs_adapter = FSAdapter(
            folder_a, folder_b, ignore_patterns=self.settings.ignore_patterns
        )
        self.ref_a = None
        self.ref_b = None
        self.source_type = "folder"

    def set_zip_source(self, zip_a: str, zip_b: str) -> None:
        """Bascule sur une comparaison de deux archives ZIP."""
        from noregress.core.zipfs import ZipAdapter

        self._close_adapters()
        self.zip_adapter = ZipAdapter(
            zip_a, zip_b, ignore_patterns=self.settings.ignore_patterns
        )
        self.ref_a = None
        self.ref_b = None
        self.source_type = "zip"

    # --- Description et validation ---------------------------------------------

    def describe_source(self) -> str:
        """Texte du bandeau source pour la source courante."""
        if self.source_type == "git" and self.git_adapter is not None:
            return (
                f"Repository: {self.git_adapter.repo_path}\n"
                f"Source A (old): {self.ref_a}\n"
                f"Source B (new): {self.ref_b}\n"
                f"Click 'Run Diff' to compare."
            )
        if self.source_type == "folder" and self.fs_adapter is not None:
            return (
                f"Folder A (old): {self.fs_adapter.dir_a}\n"
                f"Folder B (new): {self.fs_adapter.dir_b}\n"
                f"Click 'Run Diff' to compare."
            )
        if self.source_type == "zip" and self.zip_adapter is not None:
            from pathlib import Path

            return (
                f"Archive A (old): {Path(str(self.zip_adapter.zip_a_path)).name}\n"
                f"Archive B (new): {Path(str(self.zip_adapter.zip_b_path)).name}\n"
                f"Click 'Run Diff' to compare."
            )
        return (
            "Aucune source sélectionée — ouvre un repo Git, des dossiers "
            "ou des ZIPs pour commencer."
        )

    def validation_error(self) -> tuple[str, str] | None:
        """(titre, message) si le diff ne peut pas être lancé, sinon None."""
        if self.source_type is None:
            return (
                "No Source Selected",
                "Please open a Git repository (File → Open Git Repository)\n"
                "or two folders (File → Open Folders for Comparison)\n"
                "or two ZIP archives (File → Open ZIP Archives)\n"
                "before running a diff.",
            )
        if self.source_type == "git" and (
            not self.git_adapter or not self.ref_a or not self.ref_b
        ):
            return (
                "Incomplete Selection",
                "Refs are not fully selected. Please reopen the repository\n"
                "and select both Source A and Source B refs.",
            )
        if self.source_type == "folder" and not self.fs_adapter:
            return ("No Folders Selected", "Please select two folders to compare.")
        if self.source_type == "zip" and not self.zip_adapter:
            return (
                "No ZIP Archives Selected",
                "Please select two ZIP archives to compare.",
            )
        return None

    def diff_worker_kwargs(self) -> dict:
        """Arguments du DiffWorker pour la source courante (hors parent)."""
        if self.source_type == "git":
            return {
                "source_type": "git",
                "ref_a": self.ref_a,
                "ref_b": self.ref_b,
                "git_adapter": self.git_adapter,
            }
        if self.source_type == "folder":
            return {"source_type": "folder", "fs_adapter": self.fs_adapter}
        return {"source_type": "zip", "zip_adapter": self.zip_adapter}

    # --- Résultats ---------------------------------------------------------------

    def set_diff_result(self, result: DiffResult) -> None:
        """Enregistre un diff terminé — invalide l'analyse d'impact précédente."""
        self.diff_result = result
        self.impact_report = None

    # --- Fabriques ----------------------------------------------------------------

    def create_content_provider(self):
        """ContentProvider pour la source courante (version B).

        Le scénario dépendance prime : si un projet appelant est défini,
        les usages y sont cherchés au lieu de la version B des sources.
        """
        from noregress.core.content_provider import create_content_provider

        if self.project_dir:
            return create_content_provider(
                source_type="folder",
                fs_dir=self.project_dir,
                ignore_patterns=self.settings.ignore_patterns,
            )
        if self.source_type == "git" and self.git_adapter and self.ref_b:
            return create_content_provider(
                source_type="git",
                git_adapter=self.git_adapter,
                ref=self.ref_b,
            )
        if self.source_type == "folder" and self.fs_adapter:
            return create_content_provider(
                source_type="folder",
                fs_dir=str(self.fs_adapter.dir_b),
                ignore_patterns=self.settings.ignore_patterns,
            )
        if self.source_type == "zip" and self.zip_adapter:
            return create_content_provider(
                source_type="zip",
                zip_path=str(self.zip_adapter.zip_b_path),
                ignore_patterns=self.settings.ignore_patterns,
            )
        return None

    # --- Nettoyage ------------------------------------------------------------------

    def _close_adapters(self) -> None:
        """Ferme les adapters de la source précédente avant d'en ouvrir une autre."""
        if self.git_adapter is not None:
            self.git_adapter.close()
            self.git_adapter = None
        if self.zip_adapter is not None:
            self.zip_adapter.close()
            self.zip_adapter = None
        self.fs_adapter = None

    def close(self) -> None:
        """Ferme tous les adapters (appelé à la fermeture de l'application)."""
        self._close_adapters()
