"""LLM prompt builder — constructs prompts for impact analysis.

The prompts are designed to guide the LLM to produce structured JSON output
that can be parsed into an LLMResponse. The prompt includes:
- The changed symbol (old vs new signature)
- The unified diff snippet of the changed lines
- Known references / callers
- Instructions to assess risk and suggest mitigations

The prompt gives the LLM enough code context to reason about actual
side effects — not just "a function changed" but "here is the old code,
here is the new code, here is what calls it."
"""

from __future__ import annotations

import json
import re

from noregress.core.impact.analyzer import ImpactItem

# Rôle et langue de l'assistant — envoyé comme message "system" distinct
# (les instructions de tâche restent dans le message utilisateur).
SYSTEM_PROMPT = (
    "Tu es un développeur senior en revue de code. Tu analyses des risques "
    "de non-régression entre deux versions d'un code. "
    "IMPORTANT : réponds UNIQUEMENT en français."
)


def build_impact_prompt(item: ImpactItem, source_a: str, source_b: str) -> str:
    """Build a structured prompt for LLM-based impact analysis.

    Args:
        item: The ImpactItem from static analysis (contains change details,
              code context, diff snippet, and references).
        source_a: Label for the old version (e.g. "main@abc123").
        source_b: Label for the new version (e.g. "feature@def456").

    Returns:
        A prompt string instructing the LLM to analyze the change and respond in JSON.
    """
    # --- Context section: what changed and where ---
    context_parts: list[str] = [
        "## Change Context",
        f"- Source A (old): {source_a}",
        f"- Source B (new): {source_b}",
        f"- File: {item.file_path}",
        f"- Symbol: {item.symbol_name} ({item.symbol_kind})",
        f"- Change type: {item.change_type}",
    ]

    # --- Execution trace (coverage) ---
    if item.executed is False:
        context_parts.append(
            "- ATTENTION : ce symbole n'a JAMAIS été exécuté pendant les tests "
            "de l'utilisateur (trace de couverture fournie). Une régression ici "
            "ne serait PAS détectée par sa suite de tests — sois plus sévère."
        )
    elif item.executed is True:
        context_parts.append(
            "- Ce symbole a été exécuté pendant les tests de l'utilisateur "
            "(trace de couverture fournie)."
        )

    # --- Old vs new signatures ---
    if item.old_signature and item.new_signature:
        context_parts.append("")
        context_parts.append("### Old signature")
        context_parts.append(f"```\n{item.old_signature}\n```")
        context_parts.append("### New signature")
        context_parts.append(f"```\n{item.new_signature}\n```")
    elif item.old_signature:
        context_parts.append("")
        context_parts.append("### Old definition (removed)")
        context_parts.append(f"```\n{item.old_signature}\n```")
    elif item.new_signature:
        context_parts.append("")
        context_parts.append("### New definition (added)")
        context_parts.append(f"```\n{item.new_signature}\n```")

    # --- Diff snippet (the actual changed lines) ---
    if item.diff_snippet:
        context_parts.append("")
        context_parts.append("### Diff des lignes modifiées")
        context_parts.append(f"```diff\n{item.diff_snippet}\n```")

    # --- Caller code snippets (the code that uses this symbol) ---
    if item.caller_code:
        context_parts.append("")
        title = "### Code des appelants (fichiers qui utilisent ce symbole)"
        if len(item.affected_locations) > 5:
            title += (
                f" — extraits des 5 premiers appelants sur "
                f"{len(item.affected_locations)}"
            )
        context_parts.append(title)
        context_parts.append(f"```\n{item.caller_code}\n```")

    # --- Transitive call chains (indirect impact) ---
    if item.call_chains:
        context_parts.append("")
        context_parts.append(
            "### Propagation transitive (chaînes d'appelants, du symbole "
            "modifié vers les appelants indirects)"
        )
        context_parts.append(
            "Un changement de comportement peut remonter toute la chaîne :"
        )
        for chain in item.call_chains[:10]:
            context_parts.append(f"  - {chain}")
        if len(item.call_chains) > 10:
            context_parts.append(
                f"  ... et {len(item.call_chains) - 10} chaîne(s) de plus"
            )

    # --- Known references / callers ---
    if item.affected_locations:
        context_parts.append("")
        count = str(len(item.affected_locations))
        if item.references_truncated:
            count += (
                " — liste TRONQUÉE par la recherche : d'autres références "
                "existent, traite ce nombre comme un minimum"
            )
        context_parts.append(f"### Références connues ({count})")
        for loc in item.affected_locations[:20]:
            context_parts.append(f"  - {loc}")
        if len(item.affected_locations) > 20:
            remaining = len(item.affected_locations) - 20
            context_parts.append(f"  ... et {remaining} de plus")

    context = "\n".join(context_parts)

    # --- Task instructions ---
    instructions = """## Tâche
Analyse le changement de code ci-dessus pour détecter les effets de bord potentiels :

1. **Cassures**: Les appelants existants de ce symbole vont-ils casser ?
   - Le changement de signature supprime-t-il ou renomme-t-il des paramètres ?
   - Le type de retour ou le comportement a-t-il changé ?
   - Le symbole a-t-il été complètement supprimé ?

2. **Changements de comportement**: Le nouveau code se comporte-t-il différemment ?
   - Cas limites qui ont changé (gestion des null, valeurs par défaut, gestion d'erreurs).
   - Effets de bord (état global, I/O, mutations de variables, fichiers, base de données).
   - Caractéristiques de performance (boucles, complexité, appels réseau).
   - Pour un body_changed: le comportement de la fonction a-t-il changé de manière
     observable pour ses appelants ? (valeur de retour différente, exceptions levées,
     ordre des opérations, mutations d'objets passés en paramètre).

3. **Impact sur les appelants**: D'après le code des appelants fourni ci-dessus,
   quels appelants sont les plus à risque et pourquoi ?

4. **VERDICT DE RÉGRESSION** (obligatoire et tranché) :
   - "regression" → RÉGRESSION CERTAINE : le code existant va casser ou produire
     des résultats incorrects. Ex: symbole supprimé avec appelants, signature
     incompatible, type de retour changé, comportement observable modifié.
   - "risk" → RISQUE DE RÉGRESSION : le code ne casser pas directement mais le
     comportement change de manière subtile. Ex: nouveaux effets de bord,
     gestion d'erreur modifiée, latence accrue, contrat API modifié.
   - "safe" → PAS DE RÉGRESSION : changement cosmétique, rétro-compatible,
     aucun impact observable pour les appelants.

   SOIS TRANCHÉ. Ne reste pas dans le flou. Si tu hésites entre "risk" et "safe",
   choisis "risk". Si tu hésites entre "regression" et "risk", choisis "regression".

5. **PLAN DE RECETTE** : propose une check-list de tests fonctionnels MANUELS
   ciblés sur ce changement précis, pour un testeur qui n'a PAS de suite de tests
   automatique. Chaque entrée = une action concrète + le résultat attendu, dérivés
   du diff : le cas nominal, puis les cas limites que le changement introduit ou
   modifie (bornes, valeurs nulles, branches nouvelles, gestion d'erreur).
   Ex. pour compute_discount modifié : "Passer une commande avec remise > 50 % —
   vérifier que le plafond de 50 % s'applique". 2 à 5 entrées, les plus
   discriminantes d'abord. Si le changement est purement cosmétique (verdict
   "safe" sans comportement observable modifié), liste vide.
"""

    # --- Suggestions de tests : uniquement pour les symboles modifiés
    # jamais exécutés pendant la trace — c'est là qu'est le trou de couverture.
    suggested_tests_field = ""
    if item.executed is False:
        instructions += """
6. **TESTS SUGGÉRÉS** : ce symbole modifié n'a JAMAIS été exécuté pendant les
   tests de l'utilisateur — le trou de couverture est exactement ici. Propose
   1 à 3 cas de test AUTOMATISÉS prêts à adapter, dans le framework standard
   du langage du fichier (pytest pour Python, JUnit pour Java, jest pour
   JS/TS…), ciblés sur le comportement que le changement introduit ou modifie.
   Chaque entrée : une première ligne de titre, puis le code du test.
"""
        suggested_tests_field = (
            '\n  "suggested_tests": ["Titre du test\\ncode du test", ...],'
        )

    output_format = (
        "## Format de sortie\n"
        "Réponds avec UNIQUEMENT un objet JSON (pas de markdown, pas de texte avant/après) :\n"
        "{\n"
        '  "verdict": "regression" | "risk" | "safe",\n'
        '  "severity": "info" | "warning" | "critical",\n'
        '  "summary": "Une phrase de synthèse du risque en français",\n'
        '  "reasoning": "Explication détaillée du risque en français, en référençant le code modifié et les appelants",\n'
        '  "recommendations": ["Action concrète 1", "Action concrète 2"],\n'
        '  "manual_checks": ["Action de test manuel — résultat attendu", ...],'
        f"{suggested_tests_field}\n"
        '  "affected_locations": ["fichier:ligne", ...]\n'
        "}\n"
    )

    return f"{context}\n\n{instructions}\n{output_format}"


def parse_llm_response(raw: str) -> dict:
    """Parse the LLM's JSON response into a dict.

    Handles common issues: markdown fences, trailing commas, extra text.
    """
    text = raw.strip()

    # Strip markdown code fences if present
    if text.startswith("```"):
        # Remove first line (```json or ```) and last ```
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    candidates = [text]
    # Extract JSON object from surrounding text as a second candidate
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and (start, end) != (0, len(text) - 1):
        candidates.append(text[start : end + 1])

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            # Last resort: strip trailing commas before } or ] (invalid JSON
            # that LLMs produce routinely). Only after a strict parse failed —
            # the regex could in theory touch a ",}" inside a string value.
            try:
                return json.loads(re.sub(r",\s*([}\]])", r"\1", candidate))
            except json.JSONDecodeError:
                continue
    return {"raw": raw}
