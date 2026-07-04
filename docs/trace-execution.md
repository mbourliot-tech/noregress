# Croiser le diff avec une trace d'exécution

## Le problème que ça résout

Vos tests sont verts après une montée de version — pouvez-vous livrer sereinement ?
Pas forcément : **une régression qui survit aux tests se cache par définition dans du
code modifié que vos tests n'exercent pas**. Un test ne peut pas échouer sur du code
qu'il n'exécute jamais, et il ne vous dira jamais qu'il ne l'a pas exécuté.

Cette fonctionnalité croise les symboles modifiés détectés par le diff AST avec une
**trace d'exécution** (rapport de couverture) et répond à la question clé :

> **« N symboles modifiés, dont X jamais exécutés pendant vos tests »**

Ces X symboles passent en tête du rapport : c'est là qu'il faut regarder en priorité.

Le pivot est la *trace d'exécution*, pas la « suite de tests » : la trace peut venir
d'une suite automatisée (pytest, jest, JUnit…) **ou d'une session de recette
fonctionnelle manuelle** — il suffit de lancer l'application sous instrumentation
pendant que vous la testez à la main. Les deux scénarios (projet avec ou sans tests
automatiques) sont couverts de la même façon.

## Mode d'emploi

### 1. Générer la trace sur la version B (la nouvelle)

L'instrumentation dépend de l'écosystème ; le résultat est toujours un fichier de
couverture standard.

| Écosystème | Commandes | Format produit |
|---|---|---|
| Python | `coverage run -m pytest` puis `coverage json`<br>ou recette manuelle : `coverage run monapp.py` puis `coverage json` | coverage.py JSON (`coverage.json`) |
| JS / TS | `jest --coverage --coverageReporters=lcov`<br>ou `nyc --reporter=lcov npm test` | LCOV (`lcov.info`) |
| C / C++ | compiler avec `--coverage`, exécuter, puis `lcov --capture -d . -o lcov.info`<br>ou `llvm-cov export -format=lcov` | LCOV |
| Rust | `cargo llvm-cov --lcov --output-path lcov.info` | LCOV |
| Swift / Dart | `llvm-cov export -format=lcov` / `flutter test --coverage` | LCOV |
| Java / Kotlin | JaCoCo + export Cobertura (plugin Maven/Gradle) | Cobertura XML |
| .NET | `dotnet test --collect:"XPlat Code Coverage"` (coverlet) | Cobertura XML |
| PHP | `phpunit --coverage-cobertura cobertura.xml` | Cobertura XML |

### 2. Charger la trace dans noregress

Menu **Analyse → Charger un rapport de couverture…** et sélectionner le fichier.
En CI, passer le rapport à la CLI headless :

```bash
noregress-cli --git . v1.2 v1.3 --coverage coverage.json -o rapport.md --fail-on regression
```
Le format est détecté automatiquement **sur le contenu** (pas l'extension) :

- JSON → coverage.py ;
- lignes `SF:` / `TN:` → LCOV ;
- XML avec racine `<coverage>` → Cobertura.

### 3. Relancer l'analyse d'impact

Chaque symbole modifié est alors annoté :

- **exécuté** — au moins une ligne de son corps a tourné pendant la trace ;
- **jamais exécuté** ⚠️ — le fichier est dans la trace mais le corps du symbole
  n'a jamais tourné : badge rouge, remontée en tête de liste, et le LLM est
  explicitement prévenu qu'une régression ici passerait inaperçue ;
- **sans information** — fichier absent de la trace (ou symbole supprimé, donc
  inexistant en version B) ; compté à part pour ne pas mentir.

La synthèse apparaît dans le bandeau du panneau d'impact et dans les exports
HTML / Markdown.

## Comment ça marche

```
rapport de couverture ─→ CoverageTrace {fichier → lignes exécutées}
                                        │
diff AST (tree-sitter) ─→ symboles modifiés + plage [new_line, new_end_line]
                                        │
                              ImpactAnalyzer : croisement
                                        │
                     ImpactItem.executed ∈ {True, False, None}
```

Tout le croisement repose sur une seule abstraction : `{fichier → ensemble de
lignes exécutées}` (`src/noregress/core/coverage.py`). Les trois parseurs de
formats s'y réduisent ; le reste de la chaîne (analyse, tri, prompt LLM, UI,
exports) est agnostique du langage et du format.

Deux subtilités traitées :

- **La ligne `def` est exclue** du test d'exécution quand le corps s'étend
  au-delà : coverage.py (et istanbul en JS) marquent la ligne de définition
  « exécutée » dès l'import du module, même si la fonction n'est jamais appelée.
  Sans cette exclusion, toute fonction importée passerait pour testée. Pour les
  langages compilés le cas ne se présente pas et l'exclusion est inoffensive.
- **Résolution des chemins** : les rapports contiennent souvent des chemins
  absolus (ou relatifs au répertoire où la trace a tourné), le diff des chemins
  relatifs à la racine comparée. La correspondance se fait de façon exacte puis
  par suffixe dans les deux sens, insensible à la casse et aux séparateurs —
  et n'est retenue que si elle est **unique** (un chemin ambigu vaut « sans
  information », jamais une devinette).

## Limites connues

- **Granularité au symbole, pas à la branche** : si la fonction a tourné mais pas
  la nouvelle branche `if` qu'elle contient, elle est marquée « exécutée ». Les
  items suivants du TODO (plan de recette généré depuis le diff, comparaison A/B
  des tests ciblés) visent précisément ce cas.
- La trace doit être générée sur la **version B** : une trace de la version A
  donnerait des numéros de lignes décalés.
- Un symbole d'une seule ligne (`def f(): return 1`) retombe sur sa ligne de
  définition et peut être marqué « exécuté » du seul fait de l'import.
