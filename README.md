# noregress

**Non-regression analysis tool for source code.**

Compare two versions of a codebase (Git commits/branches/tags, two folders, or two ZIP archives), visualize differences, and detect potential side effects with AI-powered impact analysis.

## Features

- **Git comparison** — diff two refs (commits, branches, tags) within the same repository
- **Folder / ZIP comparison** — compare two arbitrary directories or two ZIP archives without Git
- **Multi-language parsing** — tree-sitter powered AST analysis (Python, JS/TS, Java, C#, Go, C/C++, Rust, Ruby, PHP, Swift, Kotlin, Scala, Lua, Bash, ...)
- **Visual diff** — side-by-side file comparison with syntax highlighting
- **Side-effect analysis** — detect breaking changes (removed/renamed/signature-changed symbols) and assess risk with LLM (Ollama local or external API), including a targeted **manual test checklist** (plan de recette) and **test suggestions** for modified symbols your tests never executed
- **Execution trace crossing** — load a coverage report (coverage.py JSON, LCOV, Cobertura XML) and flag modified symbols that were **never executed during your tests** — where regressions that survive a green test suite hide. See [docs/trace-execution.md](docs/trace-execution.md) (French)
- **A/B test comparison** — run your test suite on BOTH versions; a test green on A and red on B is a **proven** regression
- **Golden run** — run the same command on both versions and compare stdout + exit code (characterization for legacy code without tests)
- **Dependency upgrade scenario** — diff the dependency's two versions while searching usages in YOUR project (the caller code)
- **Export** — generate HTML, Markdown and machine-readable JSON reports
- **Headless CLI** — run the full pipeline in CI (`noregress-cli`), with exit codes to fail the build on detected regressions

## Quick start

```bash
# Install in development mode
pip install -e ".[dev]"

# Run the application
noregress
# or
python -m noregress.main

# Run tests
pytest
```

## Headless CLI (CI)

```bash
# Compare two Git refs, cross with a coverage trace, write the report
noregress-cli --git . v1.2 v1.3 --coverage coverage.json -o report.md

# Compare two folders or two ZIP archives
noregress-cli --folders old/ new/ --llm
noregress-cli --zips delivery-a.zip delivery-b.zip --format html -o report.html

# Machine-readable JSON output (CI pipelines, tooling)
noregress-cli --git . v1.2 v1.3 --format json -o report.json

# Exit codes for CI: 0 = ok, 1 = --fail-on threshold reached, 2 = error
noregress-cli --git . v1.2 v1.3 --fail-on risk

# A/B test comparison: run your test suite on BOTH versions; a test green
# on A and red on B is a proven regression (verdict forced to REGRESSION)
noregress-cli --git . v1.2 v1.3 --ab-tests "python -m pytest --junitxml={junitxml}"

# Golden run: same command on both versions, compare stdout + exit code
# (characterization for legacy code without tests; a diff raises the
# verdict to RISK at minimum, never REGRESSION)
noregress-cli --git . v1.2 v1.3 --golden-cmd "python main.py --report"

# Dependency upgrade: diff the DEPENDENCY's two versions, but search usages
# of the changed API in YOUR project (the caller code)
noregress-cli --folders libfoo-1.2/ libfoo-2.0/ --project-dir ./my-app
```

## MCP server (agents)

Exposes the factual pipeline (AST diff per symbol, references, call chains,
coverage crossing) to an MCP agent — no LLM configuration needed in noregress:
the connected agent does the semantic reasoning itself.

```bash
pip install noregress[mcp]

noregress-mcp               # tools: open_comparison, get_symbol_impact,
                            #        search_references, get_file
noregress-mcp --allow-exec  # + run_ab_tests, run_golden (arbitrary commands)

# Register in Claude Code:
claude mcp add noregress -- noregress-mcp
```

The server ships with a companion skill (`.claude/skills/noregress/SKILL.md`)
that teaches the connected agent the analysis method: triage order, verdict
semantics (proven REGRESSION vs observed RISK), and operational pitfalls.
Claude Code picks it up automatically when working inside this repository;
copy it into your own project's `.claude/skills/` to use it elsewhere.

## Architecture

```
UI (PySide6)  →  Controllers  →  Core (diff, impact, parser)  →  Infra (git, fs, llm)
```

- **Core** is independent of Qt — fully testable in pure Python
- **LLM** layer is pluggable via litellm (Ollama / OpenAI / Anthropic / ...)
- **Workers** (QThread) keep the UI responsive during long operations

## License

MIT
