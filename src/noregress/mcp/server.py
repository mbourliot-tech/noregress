"""Serveur MCP noregress — câblage FastMCP autour de ComparisonSession.

Lancement (stdio) :

    noregress-mcp                # outils factuels seulement
    noregress-mcp --allow-exec   # + run_ab_tests / run_golden

Déclaration côté client MCP (ex. Claude Code) :

    claude mcp add noregress -- noregress-mcp

Le serveur n'appelle aucun LLM : l'agent connecté fait le raisonnement
sémantique lui-même à partir des faits exposés.
"""

from __future__ import annotations

import argparse


def create_server(allow_exec: bool = False):
    """Construit le serveur FastMCP (import du SDK ici, pas à l'import du module)."""
    from mcp.server.fastmcp import FastMCP

    from noregress.mcp.session import ComparisonSession

    mcp = FastMCP("noregress")
    session = ComparisonSession(allow_exec=allow_exec)

    @mcp.tool()
    def open_comparison(
        git_repo: str | None = None,
        ref_a: str | None = None,
        ref_b: str | None = None,
        folder_a: str | None = None,
        folder_b: str | None = None,
        zip_a: str | None = None,
        zip_b: str | None = None,
        project_dir: str | None = None,
        coverage: str | None = None,
    ) -> dict:
        """Ouvre une comparaison entre deux versions et retourne la synthèse.

        Exactement une source : git_repo+ref_a+ref_b (refs Git), ou
        folder_a+folder_b (dossiers), ou zip_a+zip_b (archives).
        A = ancienne version, B = nouvelle.

        Options : project_dir = scénario montée de version d'une dépendance
        (les usages des symboles changés sont cherchés dans CE projet appelant
        au lieu de la version B) ; coverage = trace d'exécution de la version B
        (coverage.py JSON, LCOV ou Cobertura XML) pour savoir quels symboles
        modifiés n'ont jamais été exécutés.

        Calcule le diff AST + l'analyse d'impact statique une seule fois ;
        les autres outils lisent ce résultat. Remplace la comparaison
        précédente.
        """
        return session.open_comparison(
            git_repo=git_repo, ref_a=ref_a, ref_b=ref_b,
            folder_a=folder_a, folder_b=folder_b,
            zip_a=zip_a, zip_b=zip_b,
            project_dir=project_dir, coverage=coverage,
        )

    @mcp.tool()
    def get_symbol_impact(file: str, symbol: str) -> dict:
        """Détail factuel d'un symbole changé de la comparaison ouverte.

        Retourne pour ce symbole : type de changement, verdict statique,
        signatures ancienne/nouvelle, diff unifié scopé au symbole,
        références trouvées (avec flag de troncature), extraits de code des
        appelants, chaînes d'appelants transitives, exécuté ou non pendant
        la trace de couverture. `symbol` accepte le nom qualifié
        (Classe.methode) ou le nom court.
        """
        return session.get_symbol_impact(file, symbol)

    @mcp.tool()
    def search_references(name: str) -> dict:
        """Cherche les références à un nom dans la version B (ou le projet appelant).

        Recherche tree-sitter : les occurrences dans les commentaires et les
        chaînes sont exclues. `truncated` vaut true si la liste est plafonnée
        (le nombre réel est alors un minimum).
        """
        return session.search_references(name)

    @mcp.tool()
    def get_file(version: str, path: str) -> dict:
        """Contenu d'un fichier de la comparaison ouverte.

        version = 'a' (ancienne) ou 'b' (nouvelle). Le contenu est plafonné
        à 200 000 caractères (`truncated` le signale).
        """
        return session.get_file(version, path)

    if allow_exec:

        @mcp.tool()
        def run_ab_tests(command: str, timeout: int = 900) -> dict:
            """Exécute la commande de tests sur les DEUX versions et compare.

            La commande doit contenir le placeholder {junitxml} (rapport JUnit
            XML attendu), ex. : "python -m pytest --junitxml={junitxml}".
            Un test vert en A et rouge en B est une régression PROUVÉE (fait
            observé, force le verdict global à REGRESSION).
            """
            return session.run_ab_tests(command, timeout=timeout)

        @mcp.tool()
        def run_golden(command: str, timeout: int = 900) -> dict:
            """Golden run : exécute la même commande sur les DEUX versions.

            Compare la sortie standard normalisée et le code de sortie. Une
            différence est un changement de comportement OBSERVÉ mais
            possiblement voulu : le verdict global est élevé à RISK au
            minimum, jamais à REGRESSION.
            """
            return session.run_golden(command, timeout=timeout)

    return mcp


def main() -> None:
    """Point d'entrée du serveur MCP (transport stdio)."""
    parser = argparse.ArgumentParser(
        prog="noregress-mcp",
        description="Serveur MCP noregress — faits de non-régression pour un agent.",
    )
    parser.add_argument(
        "--allow-exec",
        action="store_true",
        help=(
            "Expose run_ab_tests et run_golden (exécution de commandes "
            "arbitraires sur les versions matérialisées) — désactivé par défaut"
        ),
    )
    args = parser.parse_args()
    create_server(allow_exec=args.allow_exec).run()


if __name__ == "__main__":
    main()
