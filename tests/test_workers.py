"""Tests for the Qt background workers (DiffWorker, ImpactWorker, ChatWorker).

Le câblage threading + signaux : résultat émis, erreur propagée, annulation
silencieuse, repli statique quand le LLM est injoignable. La logique métier
elle-même est testée dans test_cli / test_impact_analyzer (pipeline partagé).
"""

from __future__ import annotations

from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, SymbolChange
from noregress.core.fs import FSAdapter
from noregress.llm.base import LLMResponse
from noregress.ui.workers.chat_worker import ChatWorker
from noregress.ui.workers.diff_worker import DiffWorker
from noregress.ui.workers.impact_worker import ImpactWorker

_TIMEOUT_MS = 15000


def _make_folders(tmp_path) -> FSAdapter:
    for name, content in (("a", "def helper(x):\n    return x * 2\n"),
                          ("b", "def helper(x):\n    return x * 3\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "lib.py").write_text(content, encoding="utf-8")
    return FSAdapter(str(tmp_path / "a"), str(tmp_path / "b"))


def _diff_result_with_removed_symbol() -> DiffResult:
    fd = FileDiff(path="lib.py", status=FileStatus.MODIFIED)
    fd.symbol_changes.append(SymbolChange(
        symbol_name="helper",
        symbol_kind="function",
        change_type="removed",
        old_line=1,
        old_signature="def helper(x):",
    ))
    return DiffResult(source_a="a", source_b="b", file_diffs=[fd])


class _UnreachableProvider:
    """Double de LLMProvider dont le health check échoue."""

    config = None
    _model = "fake-model"

    def __init__(self):
        self.analyze_called = False

    def health_check(self) -> bool:
        return False

    def analyze(self, prompt: str) -> LLMResponse:
        self.analyze_called = True
        return LLMResponse()


class TestDiffWorker:
    def test_folder_diff_emits_finished_diff(self, qtbot, tmp_path):
        worker = DiffWorker(source_type="folder", fs_adapter=_make_folders(tmp_path))

        with qtbot.waitSignal(worker.finished_diff, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        result = blocker.args[0]
        assert [fd.path for fd in result.file_diffs] == ["lib.py"]
        assert result.file_diffs[0].status == FileStatus.MODIFIED

    def test_unknown_source_type_emits_error(self, qtbot):
        worker = DiffWorker(source_type="carbone")

        with qtbot.waitSignal(worker.error, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        assert "carbone" in blocker.args[0]

    def test_cancelled_worker_emits_nothing(self, qtbot, tmp_path):
        worker = DiffWorker(source_type="folder", fs_adapter=_make_folders(tmp_path))
        received: list[object] = []
        worker.finished_diff.connect(received.append)
        worker.error.connect(received.append)

        worker.cancel()
        # `finished` (signal de base QThread) part même sans résultat émis
        with qtbot.waitSignal(worker.finished, timeout=_TIMEOUT_MS):
            worker.start()
        worker.wait()

        assert received == []


class TestImpactWorker:
    def test_static_analysis_emits_report(self, qtbot):
        worker = ImpactWorker(_diff_result_with_removed_symbol())

        with qtbot.waitSignal(worker.finished_analysis, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        report = blocker.args[0]
        assert len(report.items) == 1
        assert report.items[0].symbol_name == "helper"
        assert report.items[0].change_type == "removed"

    def test_llm_unreachable_falls_back_to_static(self, qtbot):
        provider = _UnreachableProvider()
        worker = ImpactWorker(
            _diff_result_with_removed_symbol(), llm_provider=provider
        )

        with qtbot.waitSignal(worker.finished_analysis, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        report = blocker.args[0]
        assert provider.analyze_called is False
        assert len(report.items) == 1
        assert report.items[0].llm_reasoning == ""


class _ChatProvider:
    """Double de LLMProvider avec un chat() contrôlable."""

    def __init__(self, reply: str = "", raise_exc: Exception | None = None):
        self.reply = reply
        self.raise_exc = raise_exc
        self.prompts: list[str] = []

    def chat(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.reply


class TestChatWorker:
    def test_reply_emitted_on_finished_chat(self, qtbot):
        provider = _ChatProvider(reply="Voici la réponse.")
        worker = ChatWorker(provider, "Explique ce diff")

        with qtbot.waitSignal(worker.finished_chat, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        assert blocker.args[0] == "Voici la réponse."
        assert provider.prompts == ["Explique ce diff"]

    def test_provider_error_emits_error_signal(self, qtbot):
        provider = _ChatProvider(raise_exc=RuntimeError("LLM injoignable"))
        worker = ChatWorker(provider, "prompt")
        replies: list[str] = []
        worker.finished_chat.connect(replies.append)

        with qtbot.waitSignal(worker.error, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        assert "LLM injoignable" in blocker.args[0]
        assert replies == []

    def test_provider_without_chat_support_emits_error(self, qtbot):
        """Un provider qui n'implémente pas chat() (défaut de la base)
        doit produire une erreur propre, pas un crash."""
        from noregress.llm.base import LLMProvider, LLMResponse

        class AnalyzeOnly(LLMProvider):
            def analyze(self, prompt: str) -> LLMResponse:
                return LLMResponse()

        worker = ChatWorker(AnalyzeOnly(), "prompt")

        with qtbot.waitSignal(worker.error, timeout=_TIMEOUT_MS) as blocker:
            worker.start()
        worker.wait()

        assert "chat" in blocker.args[0]
