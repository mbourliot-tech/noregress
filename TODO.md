# TODO — reliquat de l'audit du 2026-07-03

Classé par impact décroissant. Contexte : audit complet (core / UI / LLM-export-tests)
suivi de deux vagues de corrections (9 commits, 132 tests verts au moment d'écrire).

## 0. Croisement avec les tests — PRIORITÉ 1 (but principal de l'outil)

But utilisateur : trouver les régressions résiduelles **après** que les tests sont passés,
lors d'un passage de version. Une régression qui survit à la suite de tests se cache par
définition dans du code modifié non couvert — l'outil doit croiser le diff avec les tests.

- [ ] **Croiser le diff avec la couverture** : exécuter la suite de tests de la version B avec
      mesure de couverture (Python d'abord : `coverage.py`, rapport JSON → lignes exercées),
      puis croiser avec les symboles modifiés. Sortie : « N symboles modifiés, dont X jamais
      exercés par un test » — ces X passent en tête du verdict. Meilleur rapport signal/effort.
- [ ] **Comparaison comportementale A/B ciblée** : identifier les tests qui exercent les symboles
      modifiés, les exécuter sur les deux versions, comparer. Un test vert en A et rouge en B
      est une régression *prouvée*, plus un risque estimé.
- [ ] **Suggestions de tests ciblées** : pour les symboles modifiés non couverts, faire proposer
      au LLM des cas de test à partir du diff (le prompt contient déjà ancien code, nouveau code
      et appelants).
- [ ] **Scénario mise à jour de dépendance** : comparer les deux versions de la dépendance mais
      chercher les usages de l'API modifiée dans le projet *utilisateur* (le content provider doit
      pouvoir pointer vers un 3e arbre : le code appelant).
- [ ] Prérequis pratique : **mode CLI headless** produisant le rapport Markdown sans UI, pour
      intégrer tout ça en CI à chaque montée de version.

## 1. Analyse d'impact — précision

- [ ] **Surcharges homonymes** : deux symboles de même nom qualifié (surcharges C++/Java/TS)
      s'écrasent encore dans les maps de `ast_diff.py` (clé = `qualified_name` seul).
      Piste : clé composée avec l'arité ou liste de symboles par clé.
- [ ] **Références cherchées uniquement dans la version B** : un appelant supprimé entre A et B
      (lui-même cassé par le changement) n'est pas vu (`create_content_provider`, version "new" seule).
- [ ] **Plafonds silencieux** : 50 références (`content_provider.py`) et 5 snippets d'appelants
      (`analyzer.py`) — signaler la troncature au LLM et dans l'UI/rapport.
- [ ] **Pas de call graph** : l'impact est direct uniquement, aucune propagation transitive
      (A appelle la fonction modifiée, B appelle A → B non signalé).
- [ ] Code mort : `ImpactAnalyzer._find_references` (analyzer.py) n'est appelé nulle part.

## 2. UI — architecture et robustesse

- [ ] **Découper la MainWindow** (~1 150 lignes) : extraire un `SessionModel`/contrôleur de source
      (adaptateurs, refs, résultats, validation, `_fetch_file_content`, `_create_content_provider`).
- [ ] **Fetch de contenu inutile** : `DiffView.display` ignore ses paramètres `old_content`/`new_content` —
      soit afficher le fichier complet, soit supprimer le chargement coûteux dans `_fetch_file_content`.
- [ ] **Thème clair cassé** : couleurs sombres codées en dur (`source_label`, `impact_panel`,
      `ref_selector`, `diff_view`) ; externaliser le QSS (dark.qss / light.qss).
- [ ] **Health check LLM bloquant** : jusqu'à 10 s sur le thread UI dans `settings_dialog` — à threader.
- [ ] **Gros fichiers** : `DiffView` fait un `setPlainText` intégral, gèle l'UI — virtualiser/streamer.
- [ ] Bouton **Annuler** visible pendant diff/analyse (le mécanisme `should_cancel` existe déjà).
- [ ] `ChatWorker`/`ImpactWorker` accèdent aux internes privés du provider (`_build_kwargs`, `_model`) —
      passer par une API publique.

## 3. Performances

- [ ] **Renommage de fichiers O(n·m)** : `_detect_renames` compare chaque supprimé à chaque ajouté
      avec `SequenceMatcher` sur le contenu intégral, sans borne de taille ni pré-filtre
      (dupliqué dans `fs/adapter.py` et `zipfs/adapter.py`).
- [ ] **Factoriser `FSAdapter`/`ZipAdapter`** : `get_changed_files`/`_detect_renames` quasi identiques —
      classe de base commune.
- [ ] `content[:match.start()].count("\n")` en O(n²) dans `_find_references` (si conservé).

## 4. Export / rapports

- [ ] **Double-échappement** des labels de source (`html_renderer.py` : `html.escape` + autoescape Jinja).
- [ ] **Pipes `|` non échappés** dans les cellules des tables Markdown (signatures).
- [ ] Tests négatifs d'injection (`<script>`, `&`, `|`) sur summary/reasoning/noms de symboles.
- [ ] Sécuriser durablement le `|safe` des panneaux de diff (construire des `Markup` explicites).

## 5. Tests manquants

- [ ] **Workers Qt** (`DiffWorker`, `ImpactWorker`, `ChatWorker`) : zéro test — séquencement des phases,
      health check échoué → fallback statique, annulation, propagation d'erreur (pytest-qt est installé).
- [ ] Chemin « keyring disponible mais `get_password` lève » dans `secrets.py`.
- [ ] Validation de bornes dans la config (`temperature`, `timeout`, whitelist `auth_method`) + champ
      `version` / migrations de schéma.

## 6. Divers

- [ ] Langages sans query de symboles (swift, kotlin, scala, lua, bash, php…) : `_SYMBOL_QUERIES`
      couvre 10 langages sur ~25 mappés — les autres n'ont que le diff texte.
- [ ] `_on_open_repo`/`_on_open_folders` ne ferment pas un `_zip_adapter` encore ouvert (fuite de handle
      au changement de source).
- [ ] `datetime.now()` sans timezone dans les exports.
- [ ] Prompt LLM : fences markdown mal formées autour des signatures (`prompts.py`), pas de system
      prompt distinct ; « trailing commas » promis par la docstring de `parse_llm_response` mais
      jamais implémenté.

## Validation recommandée avant la suite

- [ ] Tester l'application de bout en bout sur un vrai couple de versions (Git + dossiers + ZIP)
      pour valider les changements des deux vagues en conditions réelles.
