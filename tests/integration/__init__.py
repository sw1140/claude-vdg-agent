"""Integration / end-to-end tests.

Exercises full pipelines that match the user scenarios in
``docs/vdg-agent-user-scenarios.md``:

- ``test_sc001_analyst_csv.py``   — SC-001 (analyst, CSV, 100k rows)
- ``test_sc002_agent_markdown.py``— SC-002 (AI agent, Markdown, reproducible)
- ``test_sc003_developer_bulk.py``— SC-003 (developer, chunked, large scale)

Marked as ``integration`` in pytest; excluded from the fast CI gate by default.
"""
