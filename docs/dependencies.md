# Dependencies

Versions were checked against PyPI on 2026-10-23 and pinned exactly in `pyproject.toml`.

| Package | Version | Use | License |
|---|---|---|---|
| pydantic | 2.14.1 | Boundary schemas (runtime) | MIT |
| pyarrow | 26.0.0 | Parquet I/O (optional extra `parquet`) | Apache-2.0 |
| pytest | 9.1.1 | Tests (dev) | MIT |
| hypothesis | 6.170.8 | Property-based tests (dev) | MPL-2.0 |

Python 3.13 (the project requires >= 3.12). Everything else is the standard library: `sqlite3`, `decimal`,
`tomllib`, `zoneinfo`. Optional: `keyring`, used only if you later store a data or model API key in the OS
keychain.

pydantic pulls in `pydantic-core`, `typing-extensions`, `annotated-types` and `typing-inspection`.
`uv pip install` resolves them; record exact transitive versions with `uv pip freeze > requirements.lock`
in your own environment.
