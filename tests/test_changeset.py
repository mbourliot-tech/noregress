"""Tests for core.changeset — shared change detection with bounded renames."""

from __future__ import annotations

from noregress.core import changeset
from noregress.core.changeset import compute_changed_files, detect_renames
from noregress.core.diff.models import FileStatus


def _reader(files: dict[str, bytes]):
    return lambda path: files.get(path)


class TestComputeChangedFiles:
    def test_added_deleted_modified(self):
        files_a = {"same.py": b"x = 1\n", "old.py": b"a\n", "mod.py": b"v1\n"}
        files_b = {"same.py": b"x = 1\n", "new.py": b"b\n", "mod.py": b"v2\n"}

        results = compute_changed_files(
            files_a, files_b, _reader(files_a), _reader(files_b)
        )

        assert (("old.py", FileStatus.DELETED, None)) in results
        assert (("new.py", FileStatus.ADDED, None)) in results
        assert (("mod.py", FileStatus.MODIFIED, None)) in results
        assert all(path != "same.py" for path, _, _ in results)

    def test_line_endings_only_not_modified(self):
        files_a = {"f.py": b"x = 1\r\ny = 2\r\n"}
        files_b = {"f.py": b"x = 1\ny = 2\n"}

        results = compute_changed_files(
            files_a, files_b, _reader(files_a), _reader(files_b)
        )

        assert results == []

    def test_binary_change_reported_modified(self):
        files_a = {"blob.bin": b"\x00\x01"}
        files_b = {"blob.bin": b"\x00\x02"}

        results = compute_changed_files(
            files_a, files_b, _reader(files_a), _reader(files_b)
        )

        assert results == [("blob.bin", FileStatus.MODIFIED, None)]

    def test_rename_detected(self):
        content = b"def helper(x):\n    return x * 2\n\n\ndef other(y):\n    return y\n"
        files_a = {"old_name.py": content}
        files_b = {"new_name.py": content}

        results = compute_changed_files(
            files_a, files_b, _reader(files_a), _reader(files_b)
        )

        assert results == [("new_name.py", FileStatus.RENAMED, "old_name.py")]


class TestDetectRenamesBounds:
    def test_exact_match_found_even_for_huge_files(self, monkeypatch):
        monkeypatch.setattr(changeset, "_MAX_RENAME_FUZZY_CHARS", 10)
        content = b"x" * 100  # au-delà de la borne fuzzy
        files_a = {"old.txt": content}
        files_b = {"new.txt": content}

        renames = detect_renames(
            {"old.txt"}, {"new.txt"}, _reader(files_a), _reader(files_b)
        )

        assert renames == {"old.txt": "new.txt"}

    def test_fuzzy_match_skipped_for_huge_files(self, monkeypatch):
        monkeypatch.setattr(changeset, "_MAX_RENAME_FUZZY_CHARS", 10)
        # Similaires à ~99 % mais pas identiques : la comparaison approchée
        # est refusée au-delà de la borne → pas de renommage détecté
        files_a = {"old.txt": b"x" * 100}
        files_b = {"new.txt": b"x" * 99 + b"y"}

        renames = detect_renames(
            {"old.txt"}, {"new.txt"}, _reader(files_a), _reader(files_b)
        )

        assert renames == {}

    def test_too_many_pairs_gives_up_with_log(self, monkeypatch, caplog):
        monkeypatch.setattr(changeset, "_MAX_RENAME_PAIRS", 4)
        files_a = {f"old{i}.txt": b"contenu partage identique\n" for i in range(3)}
        files_b = {f"new{i}.txt": b"contenu partage identique\n" for i in range(3)}

        with caplog.at_level("WARNING"):
            renames = detect_renames(
                set(files_a), set(files_b), _reader(files_a), _reader(files_b)
            )

        assert renames == {}
        assert "abandonnée" in caplog.text

    def test_binary_files_do_not_participate(self):
        files_a = {"old.bin": b"\x00\x01\x02"}
        files_b = {"new.bin": b"\x00\x01\x02"}

        renames = detect_renames(
            {"old.bin"}, {"new.bin"}, _reader(files_a), _reader(files_b)
        )

        assert renames == {}

    def test_quick_ratio_prefilter_keeps_real_match(self):
        # Deux fichiers proches (une ligne changée) : le pré-filtre ne doit
        # pas éliminer un vrai renommage
        old = ("ligne commune\n" * 20 + "specifique ancienne\n").encode()
        new = ("ligne commune\n" * 20 + "specifique nouvelle\n").encode()
        files_a = {"a.txt": old}
        files_b = {"b.txt": new, "loin.txt": b"rien a voir du tout\n"}

        renames = detect_renames(
            {"a.txt"}, {"b.txt", "loin.txt"}, _reader(files_a), _reader(files_b)
        )

        assert renames == {"a.txt": "b.txt"}
