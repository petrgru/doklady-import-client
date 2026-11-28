# Contributing / Přispívání

Repository obsahuje Windows tray konektor stahující schválené doklady ze
serveru Doklady Import a importující je do ERP (Pohoda).

- Vývoj a testy (Linux i Windows): `uv sync`, `uv run pybabel compile -d
  src/doklady_import/locales -D doklady_client`, `uv run ruff check .`,
  `uv run mypy`, `uv run pytest`.
- Release builda `build-client.yml` na tagu `client-v*`; binárky se podepisují
  přes SignPath ([zásady](docs/code-signing-policy.md)).
- Nový ERP systém se přidává jako balíček v `src/doklady_import/connectors/`
  ([návod](docs/connectors.md)).
- Kontrakt serverového API je synchronizovaný do
  [`server-api/openapi.json`](server-api) – nemění se ručně.

This repository hosts the Windows tray connector. Run the toolchain commands
above before opening a pull request; CI enforces ruff, mypy (strict) and
pytest. New connectors belong under `src/doklady_import/connectors/`.
