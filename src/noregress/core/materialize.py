"""Matérialisation des deux versions sur disque.

Nécessaire pour exécuter des commandes sur chaque version (tests A/B,
golden run) : dossiers utilisés tels quels, archives ZIP extraites dans un
dossier temporaire, refs Git montées en ``git worktree`` détachés puis
supprimées à la sortie. Extrait de la CLI pour être partagé avec le
serveur MCP.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)


@contextmanager
def materialized_versions(
    git: tuple[str, str, str] | list[str] | None = None,
    folders: tuple[str, str] | list[str] | None = None,
    zips: tuple[str, str] | list[str] | None = None,
):
    """Fournit (dir_a, dir_b) sur disque pour la source donnée.

    Exactement une des trois sources doit être renseignée :
    ``git`` = (repo, ref_a, ref_b), ``folders`` = (dir_a, dir_b),
    ``zips`` = (zip_a, zip_b).
    """
    if folders:
        yield folders[0], folders[1]
    elif zips:
        import zipfile

        with tempfile.TemporaryDirectory(prefix="noregress-ab-") as tmp:
            dir_a, dir_b = Path(tmp) / "a", Path(tmp) / "b"
            zipfile.ZipFile(zips[0]).extractall(dir_a)
            zipfile.ZipFile(zips[1]).extractall(dir_b)
            yield str(dir_a), str(dir_b)
    elif git:
        from git import Repo

        repo_path, ref_a, ref_b = git
        repo = Repo(repo_path)
        tmp = tempfile.mkdtemp(prefix="noregress-ab-")
        wt_a, wt_b = str(Path(tmp) / "a"), str(Path(tmp) / "b")
        repo.git.worktree("add", "--detach", wt_a, ref_a)
        try:
            repo.git.worktree("add", "--detach", wt_b, ref_b)
            yield wt_a, wt_b
        finally:
            for wt in (wt_a, wt_b):
                try:
                    repo.git.worktree("remove", "--force", wt)
                except Exception:
                    logger.warning("Worktree non supprimé : %s", wt)
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        raise ValueError("Aucune source à matérialiser (git, folders ou zips requis).")
