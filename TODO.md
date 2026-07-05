# TODO — reliquat de l'audit du 2026-07-03

Classé par impact décroissant. Contexte : audit complet (core / UI / LLM-export-tests)
suivi de deux vagues de corrections (9 commits, 132 tests verts au moment d'écrire).

## 0. Croisement avec l'exécution des tests — PRIORITÉ 1 (but principal de l'outil)

But utilisateur : trouver les régressions résiduelles **après** que les tests sont passés,
lors d'un passage de version. Une régression qui survit aux tests se cache par définition
dans du code modifié non exercé. Deux scénarios à couvrir : projet AVEC suite de tests
automatiques, et projet SANS (tests fonctionnels manuels uniquement — legacy, livraisons).
Le pivot : raisonner en **trace d'exécution**, pas en « suite de tests ».

- [x] **Croiser le diff avec une trace d'exécution** (couvre les deux scénarios) :
      instrumenter la version B avec `coverage.py` (Python d'abord ; rapport JSON → lignes
      exercées), que l'exécution vienne de la suite pytest **ou d'une session de tests
      fonctionnels manuels** (`coverage run monapp.py` pendant la recette). Croiser avec les
      symboles modifiés. Sortie : « N symboles modifiés, dont X jamais exécutés pendant vos
      tests » — ces X passent en tête du verdict. Meilleur rapport signal/effort.
      *Fait (2026-07-04)* : `core/coverage.py` (CoverageTrace : parsing `coverage json`,
      résolution de chemins par suffixe, ligne `def` exclue car exécutée à l'import),
      `SymbolChange.new_end_line`, annotation `ImpactItem.executed` + tri en tête,
      synthèse `ImpactReport.coverage_summary`, contexte dans le prompt LLM, action
      « Charger un rapport de couverture… » (menu Analyse), badge UI, exports HTML/MD.
      20 tests. Reste : validation de bout en bout sur une vraie trace.
      *Généralisé au-delà de Python (2026-07-04)* : formats LCOV (C/C++, JS/TS, Rust,
      Swift, Dart…) et Cobertura XML (Java, .NET, PHP…) en plus de coverage.py JSON,
      détection automatique sur le contenu (`CoverageTrace.from_file`). 9 tests de plus.
- [x] **Plan de recette généré depuis le diff** (scénario sans tests automatiques) :
      produire une check-list de tests fonctionnels ciblée par symbole modifié à partir du
      contexte déjà présent dans le prompt LLM (ancien code, nouveau code, appelants).
      Ex. « compute_discount a changé : vérifier commande avec remise > 50 %, sans remise,
      montant nul ». Peu coûteux (variante du prompt + section du rapport), forte valeur.
      *Fait (2026-07-04)* : consigne n° 5 + champ `manual_checks` dans le prompt/JSON,
      propagé LLMResponse → ImpactItem, section « 🧪 Plan de recette » par item dans
      l'UI, section agrégée « Plan de recette » dans les exports HTML/MD (check-list
      `- [ ]`, symboles jamais exécutés en tête grâce au tri couverture). 4 tests.
- [x] **Comparaison comportementale A/B ciblée** (scénario avec tests) : identifier les tests
      qui exercent les symboles modifiés, les exécuter sur les deux versions, comparer.
      Un test vert en A et rouge en B est une régression *prouvée*, plus un risque estimé.
      *Fait (2026-07-04), version suite complète* : `core/abtest.py` (commande de tests
      avec placeholder `{junitxml}`, parsing JUnit XML, classification prouvée/réparé/
      nouveau/disparu), CLI `--ab-tests`/`--ab-timeout` (matérialisation : dossiers directs,
      `git worktree` détachés, ZIP extraits), régression prouvée → verdict global forcé à
      REGRESSION, sections exports HTML/MD. 9 tests dont e2e pytest réel. Restent le
      *ciblage* (n'exécuter que les tests touchant les symboles modifiés — nécessite la
      couverture par test) et l'intégration UI.
- [x] **Tests de caractérisation générés** (scénario sans tests, ambitieux) : générer des tests
      golden-master qui capturent le comportement de la version A sur les symboles modifiés,
      les exécuter sur B ; toute différence = changement de comportement à examiner. Fragile
      (dépendances, effets de bord) mais seule voie vers une régression prouvée sans suite
      de tests existante.
      *Fait, niveau 1 (2026-07-04)* : `core/goldenrun.py` — `--golden-cmd` exécute la même
      commande sur les deux versions matérialisées, compare stdout normalisé + code de
      sortie ; différence = verdict élevé à RISK minimum (jamais REGRESSION), diff plafonné
      400 lignes, `--golden-timeout`, sections exports HTML/MD. 13 tests, validé en réel
      mode git. **Niveau 2 différé** (capture/replay des appels réels : Python seul,
      fonctions de module, args picklables — périmètre strict si repris) ; masques regex
      de non-déterminisme à ajouter si le besoin se confirme.
- [x] **Suggestions de tests ciblées** : pour les symboles modifiés non exercés, faire proposer
      au LLM des cas de test à partir du diff.
      *Fait (2026-07-04)* : consigne n° 6 + champ `suggested_tests` ajoutés au prompt
      **uniquement quand `item.executed is False`** (le trou de couverture est là, pas
      de bruit ailleurs) ; 1-3 cas de test automatisés (titre + code, framework standard
      du langage), propagés jusqu'à l'UI (snippets sélectionnables) et aux exports
      (fences de code). 5 tests.
- [x] **Scénario mise à jour de dépendance** : comparer les deux versions de la dépendance mais
      chercher les usages de l'API modifiée dans le projet *utilisateur* (le content provider doit
      pouvoir pointer vers un 3e arbre : le code appelant).
      *Fait (2026-07-04)* : l'abstraction ContentProvider le permettait déjà — ajout du
      câblage : CLI `--project-dir DOSSIER` et UI « Définir le projet appelant… »
      (menu Analyse ; annuler le dialogue retire le réglage). Une API supprimée encore
      appelée dans le projet → REGRESSION prouvée statiquement, exit 1. 3 tests.
- [x] Prérequis pratique : **mode CLI headless** produisant le rapport Markdown sans UI, pour
      intégrer tout ça en CI à chaque montée de version.
      *Fait (2026-07-04)* : `noregress-cli` (`src/noregress/cli.py`) — sources git/dossiers/ZIP,
      `--coverage`, `--llm` (config de l'appli), `--output`/`--format` (md/html, déduit de
      l'extension), `--fail-on regression|risk|none` → codes de sortie 0/1/2 pour la CI.
      La boucle de diff triplée de DiffWorker a été extraite dans `core/pipeline.py`
      (compute_diff, sans Qt), partagée worker/CLI. 8 tests bout en bout.

## 1. Analyse d'impact — précision

- [x] **Surcharges homonymes** : deux symboles de même nom qualifié (surcharges C++/Java/TS)
      s'écrasent encore dans les maps de `ast_diff.py` (clé = `qualified_name` seul).
      Piste : clé composée avec l'arité ou liste de symboles par clé.
      *Fait (2026-07-04)* : `ast_diff` groupe par `qualified_name` (listes), apparie les
      surcharges par signature canonique, les restes dans l'ordre du source →
      signature_changed ; `_detect_symbol_renames` retourne des paires d'objets au lieu
      de noms. 3 tests C++/Java.
- [ ] **Références cherchées uniquement dans la version B** : un appelant supprimé entre A et B
      (lui-même cassé par le changement) n'est pas vu (`create_content_provider`, version "new" seule).
      Sémantique correcte pour la régression — non prioritaire.
- [x] **Plafonds silencieux** : 50 références (`content_provider.py`) et 5 snippets d'appelants
      (`analyzer.py`) — signaler la troncature au LLM et dans l'UI/rapport.
      *Fait (2026-07-04)* : `search_references` cherche max_results+1 et retourne
      `(résultats, truncated)` ; propagé via `ImpactItem.references_truncated` dans le
      prompt LLM, les exports HTML/MD (« 50+ (liste tronquée) ») et l'ImpactPanel.
      5 tests, validé en réel.
- [x] **Pas de call graph** : l'impact est direct uniquement, aucune propagation transitive
      (A appelle la fonction modifiée, B appelle A → B non signalé).
      *Fait (2026-07-04)* : `core/impact/callgraph.py` — remontée des appelants des
      appelants (profondeur 3, fan-out 8, 20 chaînes max, cycles coupés), seules les
      chaînes maximales ≥ 2 maillons rapportées ; `ImpactItem.call_chains` → prompt LLM,
      exports, ImpactPanel. 9 tests, validé en réel.
- [x] **Double signalement classe + méthode** : un corps de méthode modifié produit deux items
      (la classe englobante ET la méthode — constaté en recette réelle le 2026-07-04) ; et le
      `diff_snippet` étant par fichier, plusieurs symboles du même fichier montrent le même
      diff au LLM. Piste : exclure le body_changed d'un scope si un enfant est déjà signalé ;
      découper le diff_snippet par plage de lignes du symbole.
      *Fait (2026-07-04)* : filtre en fin d'`enrich_with_ast_diff` (body_changed d'un scope
      supprimé si un enfant `Scope.x` est signalé ; un changement de classe hors méthodes
      reste signalé) + `_build_diff_snippet(fd, sc)` filtre les hunks par plages du symbole
      (`old_end_line` ajouté à SymbolChange), repli fichier entier si aucun hunk ne matche.
      Mesuré sur la recette du jour : 11 items → 6. 4 tests.
- [x] Code mort : `ImpactAnalyzer._find_references` (analyzer.py) n'est appelé nulle part.
      *Fait (2026-07-05)* : supprimé (avec l'import `re` devenu orphelin).

## 2. UI — architecture et robustesse

- [x] **Découper la MainWindow** (~1 150 lignes) : extraire un `SessionModel`/contrôleur de source
      (adaptateurs, refs, résultats, validation, `_fetch_file_content`, `_create_content_provider`).
      *Fait (2026-07-04)* : `ui/session.py` — `SourceSession` sans import Qt (source ouverte,
      résultats, project_dir, validation, content provider, fermeture des adapters au
      changement de source). MainWindow 1236 → 959 lignes (dialogues + câblage). 12 tests.
- [x] **Fetch de contenu inutile** : `DiffView.display` ignore ses paramètres `old_content`/`new_content` —
      soit afficher le fichier complet, soit supprimer le chargement coûteux dans `_fetch_file_content`.
      *Fait (2026-07-04)* : paramètres supprimés de `DiffView.display(fd)`,
      `_fetch_file_content` supprimé de MainWindow (un `git show` par clic = gel évité).
- [x] **Thème clair cassé** : couleurs sombres codées en dur (`source_label`, `impact_panel`,
      `ref_selector`, `diff_view`) ; externaliser le QSS (dark.qss / light.qss).
      *Fait (2026-07-04)* : `ui/theme.py` — palette centralisée dark/light + `stylesheet()`,
      `set_theme()` avant construction des widgets, bascule à chaud (DiffView.refresh_theme).
      8 tests + smoke test des deux thèmes. Reste : recette visuelle du thème clair
      (à faire par l'utilisateur).
- [x] **Health check LLM bloquant** : jusqu'à 10 s sur le thread UI dans `settings_dialog` — à threader.
      *Fait (2026-07-04)* : `HealthCheckWorker` (QThread, signal `result(ok, error)`,
      deleteLater) — plus de gel.
- [x] **Gros fichiers** : `DiffView` fait un `setPlainText` intégral, gèle l'UI — virtualiser/streamer.
      *Fait (2026-07-05), approche pragmatique* : plafond de 5 000 lignes par panneau
      (`_MAX_DISPLAY_LINES`) + ligne d'avertissement de troncature renvoyant vers les
      exports (diff complet). Pas de virtualisation : le plafond suffit à éviter le gel.
      2 tests (tests/test_diff_view.py).
- [x] Bouton **Annuler** visible pendant diff/analyse (le mécanisme `should_cancel` existe déjà).
      *Fait (2026-07-05)* : bouton dans la barre de statut, même visibilité que la barre
      de progression (`_show_progress`/`_hide_progress`), câblé sur `worker.cancel()` ;
      le chemin « annulé » (fin sans résultat ni erreur) réarme l'UI dans
      `_release_*_worker`. Validé par smoke offscreen.
- [x] `ChatWorker` accède aux internes privés du provider (`_build_kwargs`, chat_worker.py:40) —
      passer par une API publique. (`ImpactWorker` n'y touche plus — vérifié le 2026-07-05.)
      *Fait (2026-07-05)* : méthode publique `LLMProvider.chat(prompt)` (défaut
      NotImplementedError dans la base, implémentation LiteLLM) ; ChatWorker ne touche
      plus aucun interne.

## 3. Performances

- [x] **Renommage de fichiers O(n·m)** : `_detect_renames` compare chaque supprimé à chaque ajouté
      avec `SequenceMatcher` sur le contenu intégral, sans borne de taille ni pré-filtre
      (dupliqué dans `fs/adapter.py` et `zipfs/adapter.py`).
      *Fait (2026-07-05)* : logique partagée extraite dans `core/changeset.py` — égalité exacte
      d'abord, pré-filtre `quick_ratio`, comparaison approchée refusée > 200 k caractères,
      détection abandonnée (loggée) > 10 000 paires, contenus ajoutés lus une seule fois.
- [x] **Factoriser `FSAdapter`/`ZipAdapter`** : `get_changed_files`/`_detect_renames` quasi identiques —
      classe de base commune.
      *Fait (2026-07-05)* : pas de classe de base — `compute_changed_files(paths, lecteurs d'octets)`
      dans `core/changeset.py`, les deux adapters ne gardent que la découverte de fichiers.
- [x] `content[:match.start()].count("\n")` en O(n²) dans `_find_references` (si conservé).
      *Fait (2026-07-05)* : sans objet, `_find_references` supprimé.

## 4. Export / rapports

- [x] **Double-échappement** des labels de source (`html_renderer.py` : `html.escape` + autoescape Jinja).
      *Fait (2026-07-05)* : `html.escape` retiré, l'autoescape Jinja suffit.
- [x] **Pipes `|` non échappés** dans les cellules des tables Markdown (signatures).
      *Fait (2026-07-05)* : filtre `md_cell` (`|` → `\|`, retour à la ligne → espace) sur les
      cellules de « Symbol Changes Detail ».
- [x] Tests négatifs d'injection (`<script>`, `&`, `|`) sur summary/reasoning/noms de symboles.
      *Fait (2026-07-05)* : 4 tests dans TestEscaping — summary/llm_reasoning/symbol_name
      HTML (script, img onerror, &), contenu des panneaux de diff, cellules Markdown.
- [x] Sécuriser durablement le `|safe` des panneaux de diff (construire des `Markup` explicites).
      *Fait (2026-07-05)* : `_render_diff_pane` retourne un `markupsafe.Markup` construit
      via `Markup.format` (échappement automatique du contenu), `|safe` retiré du
      template — une chaîne brute qui arriverait là serait ré-échappée par l'autoescape.

## 5. Tests manquants

- [x] **Workers Qt** (`DiffWorker`, `ImpactWorker`, `ChatWorker`) : zéro test — séquencement des phases,
      health check échoué → fallback statique, annulation, propagation d'erreur (pytest-qt est installé).
      *Fait pour Diff/Impact (2026-07-05)* : tests/test_workers.py (résultat émis, erreur propagée,
      annulation silencieuse, repli statique si LLM injoignable).
      *ChatWorker fait (2026-07-05)* : réponse émise, erreur propagée, provider sans
      chat() → erreur propre. 3 tests.
- [x] Chemin « keyring disponible mais `get_password` lève » dans `secrets.py`.
      *Fait (2026-07-05)* : 2 tests — get_password qui lève → lecture depuis le fichier
      de repli, set_password qui lève → stockage fichier et clé récupérable.
- [x] Validation de bornes dans la config (`temperature`, `timeout`, whitelist `auth_method`) + champ
      `version` / migrations de schéma.
      *Fait (2026-07-05)* : `LLMConfig.__post_init__` (temperature clampée [0, 2],
      timeout [1, 3600], repli sur défauts si non numérique, auth_method whitelistée) —
      couvre le chargement JSON ET l'UI ; `Settings.schema_version` persisté
      (SCHEMA_VERSION = 1, point d'ancrage des migrations dans `_from_dict`). 6 tests.

## 6. Divers

- [x] Langages sans query de symboles (swift, kotlin, scala, lua, bash, php…) : `_SYMBOL_QUERIES`
      couvre 10 langages sur ~25 mappés — les autres n'ont que le diff texte.
      *Fait (2026-07-04)* : queries ajoutées pour php, swift, kotlin, scala, lua, bash
      (grammaires sondées ; kotlin sans fields → repli par enfant direct dans
      `_qualify_name`, lua `Panier.total` via dot_index_expression, protocol/trait/object
      gérés). Seul yaml reste sans symboles (rien à extraire). 7 tests par langage.
- [x] `_on_open_repo`/`_on_open_folders` ne ferment pas un `_zip_adapter` encore ouvert (fuite de handle
      au changement de source).
      *Fait (2026-07-04)* : corrigé en passant par l'extraction de `SourceSession` —
      `_close_adapters()` ferme git ET zip à chaque `set_*_source` (ui/session.py).
- [x] `datetime.now()` sans timezone dans les exports.
      *Fait (2026-07-05)* : `datetime.now().astimezone()` + offset `%z` dans le format
      (HTML et Markdown). Vérifié en réel : « 2026-07-05 11:43:19 +0200 ».
- [x] Prompt LLM : fences markdown mal formées autour des signatures (`prompts.py`), pas de system
      prompt distinct ; « trailing commas » promis par la docstring de `parse_llm_response` mais
      jamais implémenté.
      *Fait (2026-07-05)* : fences ouvertes/fermées sur leur propre ligne (signatures et
      code des appelants) ; `SYSTEM_PROMPT` distinct (rôle + langue) envoyé comme message
      system par `LiteLLMProvider.analyze` ; trailing commas retirées en dernier recours
      dans `parse_llm_response` (regex appliquée seulement après échec du parse strict).
      7 tests.

## Validation recommandée avant la suite

- [x] Tester l'application de bout en bout sur un vrai couple de versions (Git + dossiers + ZIP)
      pour valider les changements des deux vagues en conditions réelles.
      *Fait pour Git et dossiers (2026-07-04/05)* : recette UI réelle (vrai LLM + coverage,
      un vrai bug trouvé et corrigé), CLI mode git, serveur MCP en modes git et dossiers.
      *Mode ZIP fait (2026-07-05)* : recette réelle via le serveur MCP sur un module
      Dolibarr tiers (importbank 1.3.1 vs 1.3.2) — open_comparison ZIP, forage symbole,
      références, get_file OK ; un vrai risque de régression détecté (option de config
      sans valeur par défaut désactivant une fonctionnalité à la mise à niveau).
