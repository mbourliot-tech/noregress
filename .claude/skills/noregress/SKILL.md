---
name: noregress
description: >
  Méthode d'analyse de non-régression avec le serveur MCP noregress. Utiliser
  dès qu'il faut comparer deux versions d'un code (commits, dossiers, ZIP,
  montée de version d'une dépendance) pour trouver les régressions : « qu'est-ce
  qui a changé », « cette mise à jour casse-t-elle quelque chose », « comparer
  v1 et v2 », « régression », « upgrade de dépendance ». Suppose le serveur MCP
  noregress connecté (outils mcp__noregress__*).
---

# Analyser une comparaison avec noregress

Le serveur est factuel et ne raisonne pas : il fournit le diff AST par symbole,
les références, les chaînes d'appelants, la couverture et les runs A/B. **Le
raisonnement sémantique — décider si un changement est bénin ou dangereux —
c'est ton travail.**

## Séquence

1. **`open_comparison`** — une seule source : `git_repo`+`ref_a`+`ref_b`,
   `folder_a`+`folder_b`, ou `zip_a`+`zip_b`. A = ancien, B = nouveau.
   - Montée de version d'une dépendance : comparer les deux versions de la
     *dépendance* et passer `project_dir` = le projet appelant ; les références
     seront cherchées dans le code de l'utilisateur.
   - Si une trace d'exécution existe (coverage.py JSON, LCOV, Cobertura),
     passer `coverage` : les symboles modifiés jamais exécutés sont l'angle
     mort n° 1.
2. **Trier la synthèse** avant de forer. Priorité : `change_type: removed` avec
   `reference_count > 0` (appelants orphelins probables) → `executed: false`
   (modifié mais jamais exercé par la recette) → gros `reference_count`.
   Ignorer le cosmétique évident.
3. **`get_symbol_impact(file, symbol)`** seulement sur les symboles douteux —
   pas un forage systématique de toute la liste. Lire le diff scopé, les
   extraits d'appelants et les chaînes transitives.
4. **`search_references(name)`** pour vérifier une hypothèse (API renommée,
   déplacée, alias). Recherche tree-sitter : commentaires et chaînes exclus ;
   `truncated: true` = le compte est un minimum.
5. **`get_file(version, path)`** en dernier recours, pour du contexte que le
   diff scopé ne donne pas.
6. **Preuves dynamiques** (si le serveur est lancé avec `--allow-exec`) :
   - `run_ab_tests` — la commande doit contenir `{junitxml}`
     (ex. `python -m pytest --junitxml={junitxml}`). Vert en A → rouge en B =
     régression **prouvée**.
   - `run_golden` — même commande sur les deux versions, compare stdout + code
     de sortie. À réserver au legacy sans tests, avec une commande déterministe
     (timestamps/UUID dans la sortie = faux positifs).

## Sémantique des verdicts

- `regression` : fait prouvé (test vert→rouge, API supprimée encore référencée).
- `risk` : signal observé mais possiblement voulu — un diff de golden run
  n'élève jamais au-delà de RISK ; c'est un humain (ou toi, avec arguments)
  qui tranche.
- `undetermined` : le statique ne suffit pas — c'est précisément là que ton
  analyse a de la valeur. Conclus par symbole : bénin / à risque / cassé, avec
  la preuve ou le test de recette qui permettrait de trancher.

## Pièges

- Un symbole `removed` peut être un **déplacement** : avant de conclure,
  `search_references` sur son nom (et ses variantes sans underscore) dans B.
- Source git = deux worktrees complets à matérialiser pour les runs A/B et
  golden : lent sur un gros dépôt ou un dossier synchronisé (cloud). Pour
  itérer vite, préférer le mode dossiers.
- Pendant `run_ab_tests`/`run_golden`, le serveur ne répond à rien d'autre :
  ne pas lancer d'appels MCP en parallèle, prévoir le `timeout`.
- Une seule comparaison active : `open_comparison` remplace la précédente.
