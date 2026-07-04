"""CLI headless — produit le rapport noregress sans interface graphique.

Conçu pour la CI à chaque montée de version : comparer deux versions (refs
Git, dossiers ou archives ZIP), croiser avec une trace de couverture, lancer
l'analyse d'impact (statique, ou LLM avec ``--llm``) et écrire le rapport
Markdown, HTML ou JSON. Le code de sortie permet de faire échouer le job :

- 0 : verdict global sous le seuil ``--fail-on`` ;
- 1 : seuil atteint (régression détectée, ou risque avec ``--fail-on risk``) ;
- 2 : erreur (arguments, source illisible, rapport de couverture invalide…).

Exemples :
    noregress-cli --git . v1.2 v1.3 --coverage coverage.json -o rapport.md
    noregress-cli --folders ancienne/ nouvelle/ --llm --fail-on risk
    noregress-cli --zips livraison-a.zip livraison-b.zip --format html
    noregress-cli --git . v1.2 v1.3 --format json -o rapport.json
    noregress-cli --git . v1.2 v1.3 --ab-tests "python -m pytest --junitxml={junitxml}"
"""

from __future__ import annotations

import argparse
import logging
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from noregress.config.settings import Settings
from noregress.core.content_provider import create_content_provider
from noregress.core.coverage import CoverageTrace
from noregress.core.impact.analyzer import ImpactAnalyzer, ImpactReport, Verdict
from noregress.core.pipeline import compute_diff
from noregress.export.html_renderer import render_html, render_markdown
from noregress.export.json_renderer import render_json

logger = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="noregress-cli",
        description=(
            "Analyse de non-régression headless : compare deux versions, "
            "croise avec une trace de couverture et produit le rapport."
        ),
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--git",
        nargs=3,
        metavar=("REPO", "REF_A", "REF_B"),
        help="Compare deux refs (commits, branches, tags) d'un dépôt Git",
    )
    source.add_argument(
        "--folders",
        nargs=2,
        metavar=("DIR_A", "DIR_B"),
        help="Compare deux dossiers (A = ancienne version, B = nouvelle)",
    )
    source.add_argument(
        "--zips",
        nargs=2,
        metavar=("ZIP_A", "ZIP_B"),
        help="Compare deux archives ZIP (A = ancienne version, B = nouvelle)",
    )
    parser.add_argument(
        "--coverage",
        metavar="RAPPORT",
        help="Trace d'exécution de la version B (coverage.py JSON, LCOV ou Cobertura XML)",
    )
    parser.add_argument(
        "--project-dir",
        metavar="DOSSIER",
        help=(
            "Scénario montée de version d'une dépendance : les deux sources "
            "comparées sont les versions de la DÉPENDANCE, et les usages des "
            "symboles modifiés sont cherchés dans CE projet (le code appelant) "
            "au lieu de la version B"
        ),
    )
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Analyse LLM (configuration lue dans les paramètres de l'application)",
    )
    parser.add_argument(
        "-o",
        "--output",
        metavar="FICHIER",
        help="Fichier de sortie du rapport (défaut : stdout)",
    )
    parser.add_argument(
        "--format",
        choices=("md", "html", "json"),
        default=None,
        help="Format du rapport (défaut : déduit de l'extension de --output, sinon md)",
    )
    parser.add_argument(
        "--fail-on",
        choices=("regression", "risk", "none"),
        default="regression",
        help="Seuil du code de sortie 1 (défaut : regression)",
    )
    parser.add_argument(
        "--ab-tests",
        metavar="COMMANDE",
        help=(
            "Comparaison A/B : exécute cette commande de tests sur les DEUX "
            "versions et compare les issues test par test (vert en A → rouge "
            "en B = régression prouvée, verdict forcé à REGRESSION). La "
            "commande doit contenir {junitxml}, remplacé par le chemin du "
            "rapport JUnit attendu. Ex. : \"python -m pytest --junitxml={junitxml}\""
        ),
    )
    parser.add_argument(
        "--ab-timeout",
        type=int,
        default=900,
        metavar="SECONDES",
        help="Timeout de chaque exécution de tests A/B (défaut : 900 s)",
    )
    parser.add_argument(
        "--golden-cmd",
        metavar="COMMANDE",
        help=(
            "Golden run (test de caractérisation, pour le legacy sans suite "
            "de tests) : exécute cette commande sur les DEUX versions et "
            "compare la sortie standard et le code de sortie. Une différence "
            "= changement de comportement observé, verdict élevé à RISQUE au "
            "minimum. Ex. : \"python traitement.py donnees.csv\""
        ),
    )
    parser.add_argument(
        "--golden-timeout",
        type=int,
        default=900,
        metavar="SECONDES",
        help="Timeout de chaque exécution du golden run (défaut : 900 s)",
    )
    return parser


@contextmanager
def _materialized_versions(args):
    """Fournit (dir_a, dir_b) sur disque pour exécuter les tests A/B.

    Dossiers : utilisés tels quels. ZIP : extraits dans un dossier temporaire.
    Git : deux ``git worktree`` détachés, supprimés à la sortie.
    """
    if args.folders:
        yield args.folders[0], args.folders[1]
    elif args.zips:
        import zipfile

        with tempfile.TemporaryDirectory(prefix="noregress-ab-") as tmp:
            dir_a, dir_b = Path(tmp) / "a", Path(tmp) / "b"
            zipfile.ZipFile(args.zips[0]).extractall(dir_a)
            zipfile.ZipFile(args.zips[1]).extractall(dir_b)
            yield str(dir_a), str(dir_b)
    else:
        from git import Repo

        repo_path, ref_a, ref_b = args.git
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


def _verdict_fails(report: ImpactReport, threshold: str) -> bool:
    """Le verdict global atteint-il le seuil d'échec demandé ?"""
    if threshold == "none":
        return False
    verdict = report.global_verdict
    if threshold == "regression":
        return verdict == Verdict.REGRESSION
    # threshold == "risk" : régression OU risque font échouer
    return verdict in (Verdict.REGRESSION, Verdict.RISK)


def main(argv: list[str] | None = None) -> int:
    """Point d'entrée de la CLI. Retourne le code de sortie."""
    args = _build_parser().parse_args(argv)
    settings = Settings.load()

    # Console Windows souvent en cp1252 — forcer UTF-8 sans planter sur les
    # caractères non encodables (rapport comme messages de progression).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    def info(msg: str) -> None:
        print(msg, file=sys.stderr)

    zip_adapter = None
    try:
        # --- Source ---------------------------------------------------------
        if args.git:
            from noregress.core.git import GitAdapter

            repo, ref_a, ref_b = args.git
            adapter_kwargs = {"git_adapter": GitAdapter(repo), "ref_a": ref_a, "ref_b": ref_b}
            source_type = "git"
        elif args.folders:
            from noregress.core.fs import FSAdapter

            # Un dossier manquant donnerait un diff vide, donc un faux
            # « PAS DE RÉGRESSION » en CI — on refuse explicitement.
            for folder in args.folders:
                if not Path(folder).is_dir():
                    raise FileNotFoundError(f"Dossier introuvable : {folder}")
            adapter_kwargs = {
                "fs_adapter": FSAdapter(
                    args.folders[0], args.folders[1],
                    ignore_patterns=settings.ignore_patterns,
                )
            }
            source_type = "folder"
        else:
            from noregress.core.zipfs import ZipAdapter

            zip_adapter = ZipAdapter(
                args.zips[0], args.zips[1], ignore_patterns=settings.ignore_patterns
            )
            adapter_kwargs = {"zip_adapter": zip_adapter}
            source_type = "zip"

        # --- Diff -----------------------------------------------------------
        info("Calcul du diff…")
        diff_result = compute_diff(source_type, **adapter_kwargs)
        info(f"{len(diff_result.file_diffs)} fichier(s) changé(s).")

        # --- Trace de couverture ---------------------------------------------
        coverage_trace = None
        if args.coverage:
            coverage_trace = CoverageTrace.from_file(args.coverage)
            info(f"Trace de couverture chargée ({len(coverage_trace.executed)} fichier(s)).")

        # --- Analyse d'impact -------------------------------------------------
        # Scénario dépendance : le 3e arbre (projet appelant) remplace la
        # version B pour la recherche de références.
        if args.project_dir:
            if not Path(args.project_dir).is_dir():
                raise FileNotFoundError(f"Projet appelant introuvable : {args.project_dir}")
            content_provider = create_content_provider(
                source_type="folder",
                fs_dir=args.project_dir,
                ignore_patterns=settings.ignore_patterns,
            )
            info(f"Usages cherchés dans le projet appelant : {args.project_dir}")
        elif source_type == "git":
            content_provider = create_content_provider(
                source_type="git",
                git_adapter=adapter_kwargs["git_adapter"],
                ref=adapter_kwargs["ref_b"],
            )
        elif source_type == "folder":
            content_provider = create_content_provider(
                source_type="folder",
                fs_dir=args.folders[1],
                ignore_patterns=settings.ignore_patterns,
            )
        else:
            content_provider = create_content_provider(
                source_type="zip",
                zip_path=args.zips[1],
                ignore_patterns=settings.ignore_patterns,
            )

        analyzer = ImpactAnalyzer(diff_result, content_provider, coverage_trace)

        if args.llm:
            from noregress.llm.factory import create_provider

            provider = create_provider(settings.llm)
            if provider.health_check():
                info(f"Analyse LLM ({settings.llm.provider}/{settings.llm.model})…")
                report = analyzer.analyze_with_llm(
                    provider,
                    on_progress=lambda cur, tot: info(f"  LLM {cur}/{tot}"),
                )
            else:
                info("LLM injoignable — analyse statique uniquement.")
                report = analyzer.analyze_static()
        else:
            report = analyzer.analyze_static()

        # --- Exécutions comparées sur les deux versions (A/B, golden run) ------
        if args.ab_tests or args.golden_cmd:
            with _materialized_versions(args) as (dir_a, dir_b):
                if args.ab_tests:
                    from noregress.core.abtest import run_ab_comparison

                    info("Comparaison A/B : exécution des tests sur les deux versions…")
                    report.ab_result = run_ab_comparison(
                        dir_a, dir_b, args.ab_tests, timeout=args.ab_timeout
                    )
                    info(f"  {report.ab_result.summary}")
                if args.golden_cmd:
                    from noregress.core.goldenrun import run_golden

                    info("Golden run : exécution de la commande sur les deux versions…")
                    report.golden_result = run_golden(
                        dir_a, dir_b, args.golden_cmd, timeout=args.golden_timeout
                    )
                    info(f"  {report.golden_result.summary}")

        # --- Rapport ----------------------------------------------------------
        fmt = args.format
        if fmt is None:
            out_lower = (args.output or "").lower()
            if out_lower.endswith((".html", ".htm")):
                fmt = "html"
            elif out_lower.endswith(".json"):
                fmt = "json"
            else:
                fmt = "md"
        if fmt == "html":
            content = render_html(diff_result, report)
        elif fmt == "json":
            content = render_json(diff_result, report)
        else:
            content = render_markdown(diff_result, report)

        if args.output:
            Path(args.output).write_text(content, encoding="utf-8")
            info(f"Rapport écrit : {args.output}")
        else:
            print(content)

        # --- Verdict et code de sortie ----------------------------------------
        info(f"Verdict global : {report.global_verdict.label}")
        if report.coverage_summary:
            info(f"Couverture : {report.coverage_summary}")

        return 1 if _verdict_fails(report, args.fail_on) else 0

    except Exception as exc:
        logger.debug("CLI failed", exc_info=True)
        info(f"Erreur : {exc}")
        return 2
    finally:
        if zip_adapter is not None:
            zip_adapter.close()


if __name__ == "__main__":
    sys.exit(main())
