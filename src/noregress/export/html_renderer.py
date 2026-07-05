"""HTML report renderer — generates an interactive HTML report from a DiffResult.

Uses Jinja2 templates and Pygments for syntax highlighting. The report
includes:
- A summary header with source labels and file counts
- A file tree with status badges
- Side-by-side diff views for each modified file
- An impact analysis section (if available)
"""

from __future__ import annotations

from markupsafe import Markup
from datetime import datetime

from jinja2 import Environment, select_autoescape

from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, LineType
from noregress.core.impact.analyzer import ImpactReport

# --- Templates (inline to avoid file path issues at packaging time) -----------

_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>noregress Report — {{ source_a }} → {{ source_b }}</title>
    <style>
        :root {
            --bg: #1e1e1e; --fg: #d4d4d4; --card: #252526; --border: #3c3c3c;
            --accent: #007acc; --green: #4a9; --red: #e44; --orange: #e80;
            --blue: #49c; --grey: #888;
        }
        body { background: var(--bg); color: var(--fg); font-family: -apple-system, sans-serif; margin: 0; padding: 20px; }
        h1 { color: var(--accent); border-bottom: 1px solid var(--border); padding-bottom: 10px; }
        h2 { color: var(--accent); margin-top: 30px; }
        .summary { display: flex; gap: 20px; margin: 20px 0; flex-wrap: wrap; }
        .summary-card { background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 15px 20px; min-width: 120px; }
        .summary-card .count { font-size: 28px; font-weight: bold; }
        .summary-card .label { color: var(--grey); font-size: 12px; text-transform: uppercase; }
        .file-list { list-style: none; padding: 0; }
        .file-list li { padding: 8px 12px; border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 10px; }
        .badge { padding: 2px 8px; border-radius: 4px; font-size: 12px; font-weight: bold; }
        .badge-added { background: #2d4a2d; color: var(--green); }
        .badge-modified { background: #4a3a1a; color: var(--orange); }
        .badge-deleted { background: #4a2d2d; color: var(--red); }
        .badge-renamed { background: #1a3a4a; color: var(--blue); }
        .diff-block { background: var(--card); border: 1px solid var(--border); border-radius: 6px; margin: 15px 0; overflow: hidden; }
        .diff-header { padding: 10px 15px; background: #2d2d30; border-bottom: 1px solid var(--border); font-family: monospace; }
        .diff-content { display: flex; font-family: 'Consolas', monospace; font-size: 13px; line-height: 1.5; }
        .diff-pane { flex: 1; overflow-x: auto; padding: 0; }
        .diff-pane pre { margin: 0; padding: 8px; white-space: pre; }
        .line-add { background: #2d4a2d; }
        .line-del { background: #4a2d2d; }
        .line-num { color: var(--grey); padding-right: 10px; user-select: none; text-align: right; min-width: 40px; }
        .impact-item { background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 15px; margin: 10px 0; }
        .impact-critical { border-left: 4px solid var(--red); }
        .impact-warning { border-left: 4px solid var(--orange); }
        .impact-info { border-left: 4px solid var(--blue); }
        .impact-title { font-weight: bold; margin-bottom: 8px; }
        .impact-reasoning { color: var(--grey); font-style: italic; margin: 8px 0; }
        .impact-recs { margin: 8px 0 0 20px; padding: 0; }
        .impact-recs li { margin: 4px 0; }
        .timestamp { color: var(--grey); font-size: 12px; }
        .pygments { background: #1e1e1e; }
    </style>
</head>
<body>
    <h1>noregress Report</h1>
    <p class="timestamp">Generated: {{ timestamp }}</p>
    <p><strong>Source A (old):</strong> {{ source_a }}<br>
       <strong>Source B (new):</strong> {{ source_b }}</p>

    <div class="summary">
        {% for status, count in summary.items() %}
        <div class="summary-card">
            <div class="count">{{ count }}</div>
            <div class="label">{{ status }}</div>
        </div>
        {% endfor %}
    </div>

    <h2>Changed Files ({{ file_diffs|length }})</h2>
    <ul class="file-list">
        {% for fd in file_diffs %}
        <li>
            <span class="badge badge-{{ fd.status.value }}">{{ fd.status.value|upper }}</span>
            <span style="font-family: monospace;">{{ fd.path }}</span>
            {% if fd.old_path %}<span style="color: var(--grey);">(from {{ fd.old_path }})</span>{% endif %}
            {% if fd.symbol_changes %}
            <span style="color: var(--orange); margin-left: auto;">{{ fd.symbol_changes|length }} symbol change(s)</span>
            {% endif %}
        </li>
        {% endfor %}
    </ul>

    {% if impact_report and impact_report.items %}
    <div style="text-align: center; margin: 20px 0; padding: 20px; border-radius: 8px;
                background-color: {{ impact_report.global_verdict.rgba_bg }};
                border: 3px solid {{ impact_report.global_verdict.color }};">
        <div style="font-size: 28px; font-weight: bold; color: {{ impact_report.global_verdict.color }};">
            {{ impact_report.global_verdict.label }}
        </div>
    </div>
    <h2>Analyse d'impact ({{ impact_report.items|length }} élément(s))</h2>
    {% if impact_report.coverage_summary %}
    <div style="margin: 10px 0; padding: 12px 15px; border-radius: 6px;
                background-color: rgba(228,68,68,0.12); border: 1px solid var(--red);
                color: var(--red); font-weight: bold;">
        ⚠️ Couverture des tests : {{ impact_report.coverage_summary }}
    </div>
    {% endif %}
    {% for item in impact_report.items %}
    <div class="impact-item" style="border-left: 4px solid {{ item.verdict.color }};">
        <div class="impact-title" style="color: {{ item.verdict.color }};">
            [{{ item.verdict.label }}] {{ item.symbol_kind }} '{{ item.symbol_name }}' — {{ item.change_type }}
        </div>
        <div>Fichier: <code>{{ item.file_path }}</code></div>
        {% if item.executed is sameas false %}
        <div style="color: var(--red); font-weight: bold;">
            ⚠️ Jamais exécuté pendant vos tests — une régression ici passerait inaperçue
        </div>
        {% endif %}
        <div>{{ item.summary }}</div>
        {% if item.old_signature or item.new_signature %}
        <div class="diff-block" style="margin: 8px 0;">
            <div class="diff-header">Signatures</div>
            <div class="diff-content">
                <div class="diff-pane"><pre>{% if item.old_signature %}- {{ item.old_signature }}{% endif %}

{% if item.old_signature %}Ancien: {{ item.old_signature }}{% endif %}</pre></div>
                <div class="diff-pane"><pre>{% if item.new_signature %}+ {{ item.new_signature }}{% endif %}

{% if item.new_signature %}Nouveau: {{ item.new_signature }}{% endif %}</pre></div>
            </div>
        </div>
        {% endif %}
        {% if item.diff_snippet %}
        <div class="diff-block" style="margin: 8px 0;">
            <div class="diff-header">Diff des lignes modifiées</div>
            <div class="diff-content">
                <div class="diff-pane"><pre>{{ item.diff_snippet }}</pre></div>
            </div>
        </div>
        {% endif %}
        {% if item.caller_code %}
        <div class="diff-block" style="margin: 8px 0;">
            <div class="diff-header">Code des appelants ({{ item.affected_locations|length }}{% if item.references_truncated %}+ (liste tronquée){% endif %} référence(s))</div>
            <div class="diff-content">
                <div class="diff-pane"><pre>{{ item.caller_code }}</pre></div>
            </div>
        </div>
        {% elif item.affected_locations %}
        <div>Références impactées:</div>
        <ul>
            {% for loc in item.affected_locations[:10] %}
            <li><code>{{ loc }}</code></li>
            {% endfor %}
        </ul>
        {% endif %}
        {% if item.call_chains %}
        <div>Propagation transitive (chaînes d'appelants):</div>
        <ul>
            {% for chain in item.call_chains[:10] %}
            <li><code>{{ chain }}</code></li>
            {% endfor %}
            {% if item.call_chains|length > 10 %}<li>… (+{{ item.call_chains|length - 10 }})</li>{% endif %}
        </ul>
        {% endif %}
        {% if item.llm_reasoning %}
        <div class="impact-reasoning">Analyse LLM: {{ item.llm_reasoning }}</div>
        {% endif %}
        {% if item.recommendations %}
        <div>Recommandations:</div>
        <ul class="impact-recs">
            {% for rec in item.recommendations %}
            <li>{{ rec }}</li>
            {% endfor %}
        </ul>
        {% endif %}
        {% if item.manual_checks %}
        <div>🧪 Plan de recette (tests manuels):</div>
        <ul class="impact-recs">
            {% for check in item.manual_checks %}
            <li>☐ {{ check }}</li>
            {% endfor %}
        </ul>
        {% endif %}
        {% if item.suggested_tests %}
        <div style="color: var(--red); font-weight: bold;">🧷 Tests suggérés (symbole jamais exécuté — trou de couverture):</div>
        {% for snippet in item.suggested_tests %}
        <div class="diff-block" style="margin: 8px 0;">
            <div class="diff-content"><div class="diff-pane"><pre>{{ snippet }}</pre></div></div>
        </div>
        {% endfor %}
        {% endif %}
    </div>
    {% endfor %}

    {% if impact_report.has_manual_checks %}
    <h2>Plan de recette</h2>
    <p>Check-list de tests fonctionnels manuels ciblée sur les symboles modifiés —
       à dérouler pendant la recette. Les symboles jamais exécutés pendant vos
       tests sont en tête : c'est là que les régressions passent inaperçues.</p>
    {% for item in impact_report.items %}
    {% if item.manual_checks %}
    <div class="impact-item" style="border-left: 4px solid var(--blue);">
        <div class="impact-title">
            {{ item.symbol_kind }} '{{ item.symbol_name }}' — <code>{{ item.file_path }}</code>
            {% if item.executed is sameas false %}
            <span style="color: var(--red);">⚠️ jamais exécuté pendant vos tests</span>
            {% endif %}
        </div>
        <ul class="impact-recs">
            {% for check in item.manual_checks %}
            <li>☐ {{ check }}</li>
            {% endfor %}
        </ul>
    </div>
    {% endif %}
    {% endfor %}
    {% endif %}
    {% endif %}

    {% if impact_report and impact_report.ab_result %}
    <h2>Comparaison A/B des tests</h2>
    <p>Commande : <code>{{ impact_report.ab_result.command }}</code></p>
    <p>{{ impact_report.ab_result.summary }}</p>
    {% if impact_report.ab_result.proven_regressions %}
    <div class="impact-item" style="border-left: 4px solid var(--red);">
        <div class="impact-title" style="color: var(--red);">
            ⛔ Régressions prouvées (vert en A → rouge en B)
        </div>
        <ul>
            {% for t in impact_report.ab_result.proven_regressions %}
            <li><code>{{ t }}</code></li>
            {% endfor %}
        </ul>
    </div>
    {% endif %}
    {% if impact_report.ab_result.removed %}
    <p>Tests disparus en B :
        {% for t in impact_report.ab_result.removed[:10] %}<code>{{ t }}</code> {% endfor %}
        {% if impact_report.ab_result.removed|length > 10 %}… (+{{ impact_report.ab_result.removed|length - 10 }}){% endif %}
    </p>
    {% endif %}
    {% endif %}

    {% if impact_report and impact_report.golden_result %}
    <h2>Golden run (test de caractérisation)</h2>
    <p>Commande : <code>{{ impact_report.golden_result.command }}</code></p>
    <p>{{ impact_report.golden_result.summary }}</p>
    {% if impact_report.golden_result.output_diff %}
    <div class="diff-block">
        <div class="diff-header">Diff de la sortie (A → B)</div>
        <div class="diff-content">
            <div class="diff-pane"><pre>{{ impact_report.golden_result.output_diff }}</pre></div>
        </div>
    </div>
    {% endif %}
    {% endif %}

    <h2>Diffs</h2>
    {% for fd in file_diffs %}
    {% if fd.hunks %}
    <div class="diff-block">
        <div class="diff-header">
            <span class="badge badge-{{ fd.status.value }}">{{ fd.status.value|upper }}</span>
            {{ fd.path }}
        </div>
        <div class="diff-content">
            <div class="diff-pane">
                <pre>{{ fd._old_diff_html }}</pre>
            </div>
            <div class="diff-pane">
                <pre>{{ fd._new_diff_html }}</pre>
            </div>
        </div>
    </div>
    {% endif %}
    {% endfor %}
</body>
</html>
"""

# --- Markdown template (inline) ----------------------------------------------

_MD_TEMPLATE = """\
# noregress Report

Generated: {{ timestamp }}

- **Source A (old):** `{{ source_a }}`
- **Source B (new):** `{{ source_b }}`

## Summary

| Status | Count |
|--------|-------|
{% for status, count in summary.items() %}| {{ status }} | {{ count }} |
{% endfor %}
**Total files changed:** {{ file_diffs|length }}

## Changed Files

{% for fd in file_diffs %}
- **[{{ fd.status.value|upper }}]** `{{ fd.path }}`
{%- if fd.old_path %} (from `{{ fd.old_path }}`){% endif %}
{%- if fd.symbol_changes %} — {{ fd.symbol_changes|length }} symbol change(s){% endif %}
{% endfor %}

{% if impact_report and impact_report.items %}
## Analyse d'impact ({{ impact_report.items|length }} élément(s))

{% if impact_report.coverage_summary %}
> ⚠️ **Couverture des tests : {{ impact_report.coverage_summary }}**
{% endif %}
{% for item in impact_report.items %}
### [{{ item.severity.value|upper }}] {{ item.symbol_kind }} `{{ item.symbol_name }}` — {{ item.change_type }}

- **Fichier:** `{{ item.file_path }}`
{% if item.executed is sameas false %}- **⚠️ Jamais exécuté pendant vos tests** — une régression ici passerait inaperçue
{% endif %}- **Synthèse:** {{ item.summary }}
{% if item.old_signature or item.new_signature %}
**Signatures:**
{% if item.old_signature %}- Ancien: `{{ item.old_signature }}`
{% endif %}{% if item.new_signature %}- Nouveau: `{{ item.new_signature }}`
{% endif %}{% endif %}
{% if item.diff_snippet %}
**Diff des lignes modifiées:**
```diff
{{ item.diff_snippet }}
```
{% endif %}
{% if item.caller_code %}
**Code des appelants ({{ item.affected_locations|length }}{% if item.references_truncated %}+ (liste tronquée){% endif %} référence(s)):**
```
{{ item.caller_code }}
```
{% elif item.affected_locations %}
- **Références impactées:**
{% for loc in item.affected_locations[:10] %}  - `{{ loc }}`
{% endfor %}
{% endif %}
{% if item.call_chains %}
- **Propagation transitive (chaînes d'appelants):**
{% for chain in item.call_chains[:10] %}  - `{{ chain }}`
{% endfor %}
{% endif %}
{% if item.llm_reasoning %}
- **Analyse LLM:** {{ item.llm_reasoning }}
{% endif %}
{% if item.recommendations %}
- **Recommandations:**
{% for rec in item.recommendations %}  - {{ rec }}
{% endfor %}
{% endif %}
{% if item.manual_checks %}
- **Plan de recette (tests manuels):**
{% for check in item.manual_checks %}  - [ ] {{ check }}
{% endfor %}
{% endif %}
{% if item.suggested_tests %}
- **Tests suggérés (symbole jamais exécuté — trou de couverture):**
{% for snippet in item.suggested_tests %}
```
{{ snippet }}
```
{% endfor %}
{% endif %}
{% endfor %}

{% if impact_report.has_manual_checks %}
## Plan de recette

Check-list de tests fonctionnels manuels ciblée sur les symboles modifiés — à
dérouler pendant la recette. Les symboles jamais exécutés pendant vos tests sont
en tête : c'est là que les régressions passent inaperçues.

{% for item in impact_report.items %}
{% if item.manual_checks %}
### {{ item.symbol_kind }} `{{ item.symbol_name }}` — `{{ item.file_path }}`{% if item.executed is sameas false %} ⚠️ *jamais exécuté pendant vos tests*{% endif %}

{% for check in item.manual_checks %}- [ ] {{ check }}
{% endfor %}
{% endif %}
{% endfor %}
{% endif %}
{% endif %}

{% if impact_report and impact_report.ab_result %}
## Comparaison A/B des tests

- **Commande :** `{{ impact_report.ab_result.command }}`
- {{ impact_report.ab_result.summary }}
{% if impact_report.ab_result.proven_regressions %}

### ⛔ Régressions prouvées (vert en A → rouge en B)

{% for t in impact_report.ab_result.proven_regressions %}- `{{ t }}`
{% endfor %}
{% endif %}
{% if impact_report.ab_result.removed %}
- **Tests disparus en B :** {% for t in impact_report.ab_result.removed[:10] %}`{{ t }}` {% endfor %}
{% endif %}
{% endif %}

{% if impact_report and impact_report.golden_result %}
## Golden run (test de caractérisation)

- **Commande :** `{{ impact_report.golden_result.command }}`
- {{ impact_report.golden_result.summary }}
{% if impact_report.golden_result.output_diff %}

```diff
{{ impact_report.golden_result.output_diff }}
```
{% endif %}
{% endif %}

## Symbol Changes Detail

{% for fd in file_diffs %}
{% if fd.symbol_changes %}
### `{{ fd.path }}`

| Symbol | Kind | Change | Old | New |
|--------|------|--------|-----|-----|
{% for sc in fd.symbol_changes %}| {{ sc.symbol_name|md_cell }} | {{ sc.symbol_kind }} | {{ sc.change_type }} | {{ (sc.old_signature or '')|md_cell }} | {{ (sc.new_signature or '')|md_cell }} |
{% endfor %}
{% endif %}
{% endfor %}
"""


# --- Renderers ---------------------------------------------------------------


def render_html(
    diff_result: DiffResult,
    impact_report: ImpactReport | None = None,
) -> str:
    """Generate an HTML report from a DiffResult and optional ImpactReport.

    Returns the HTML as a string. The caller can write it to a file or
    display it in a browser.
    """
    env = Environment(autoescape=select_autoescape(["html"]), enable_async=False)

    # Pre-render diff hunks for each file
    for fd in diff_result.file_diffs:
        fd._old_diff_html = _render_diff_pane(fd, "old")
        fd._new_diff_html = _render_diff_pane(fd, "new")

    template = env.from_string(_HTML_TEMPLATE)
    # Pas de html.escape ici : l'autoescape Jinja s'en charge (sinon les
    # labels sortent doublement échappés — « &amp;amp; »)
    return template.render(
        source_a=diff_result.source_a,
        source_b=diff_result.source_b,
        summary=diff_result.summary,
        file_diffs=diff_result.file_diffs,
        impact_report=impact_report,
        timestamp=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"),
    )


def render_markdown(
    diff_result: DiffResult,
    impact_report: ImpactReport | None = None,
) -> str:
    """Generate a Markdown report from a DiffResult and optional ImpactReport.

    Returns the Markdown as a string.
    """
    env = Environment(autoescape=False, enable_async=False)
    env.filters["md_cell"] = _md_cell
    template = env.from_string(_MD_TEMPLATE)

    return template.render(
        source_a=diff_result.source_a,
        source_b=diff_result.source_b,
        summary=diff_result.summary,
        file_diffs=diff_result.file_diffs,
        impact_report=impact_report,
        timestamp=datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z"),
    )


def _md_cell(value: str) -> str:
    """Échappe une valeur pour une cellule de table Markdown.

    Un ``|`` non échappé coupe la cellule (fréquent dans les signatures :
    ``int | None``), un retour à la ligne coupe la ligne de table.
    """
    return str(value).replace("|", "\\|").replace("\n", " ")


# --- Diff pane renderer ------------------------------------------------------


_DIFF_LINE_TMPL = Markup(
    '<div class="{}"><span class="line-num">{}</span>{}</div>'
)


def _render_diff_pane(file_diff: FileDiff, side: str) -> Markup:
    """Render one side (old/new) of a file diff as HTML lines.

    Produces line-numbered, color-coded HTML for embedding in the report.
    Returns an explicit ``Markup`` : le contenu des lignes est échappé par
    ``Markup.format`` — le template n'a plus besoin de ``|safe``, et une
    chaîne brute qui arriverait là serait ré-échappée par l'autoescape.
    """
    lines: list[Markup] = []

    for hunk in file_diff.hunks:
        for line in hunk.lines:
            if side == "old":
                if line.line_type in (LineType.CONTEXT, LineType.REMOVED):
                    css = "line-del" if line.line_type == LineType.REMOVED else ""
                    num = line.old_number or ""
                    lines.append(_DIFF_LINE_TMPL.format(css, num, line.content))
            else:
                if line.line_type in (LineType.CONTEXT, LineType.ADDED):
                    css = "line-add" if line.line_type == LineType.ADDED else ""
                    num = line.new_number or ""
                    lines.append(_DIFF_LINE_TMPL.format(css, num, line.content))

    if not lines:
        if file_diff.status == FileStatus.ADDED and side == "old":
            lines.append(Markup('<div><span class="line-num"></span>(file added)</div>'))
        elif file_diff.status == FileStatus.DELETED and side == "new":
            lines.append(Markup('<div><span class="line-num"></span>(file deleted)</div>'))

    return Markup("\n").join(lines)
