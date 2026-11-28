# Přídavek dalšího ERP konektoru / Adding an ERP connector

## Česky

Účetní systémy jsou oddělené v `src/doklady_import/connectors/`:

```
connectors/
├── base.py        # protokol ErpImporter – co potřebuje sync engine
└── pohoda/        # hotový konektor (datapack, importer, periods, response)
```

Postup pro nový systém (např. Money, K2, SuperNova…):

1. Vytvořit balíček `connectors/<erpsystem>/` se stejnými odpovědnostmi jako
   `pohoda/`:
   - **sestavení importu** – z `Batch` (viz `core/api.py`) vyrobit požadavek
     pro ERP (XML, CSV, API…),
   - **spuštění importu** – externí proces nebo volání API (v Pohodě
     `Pohoda.exe /XML`),
   - **parsování odpovědi** – výsledek per-položka s korelačním UUID
     (`ResponseItem`),
   - **přelom období** – reagovat na chybu uzavřeného období politikou
     z profilu (`PeriodPolicy`).
2. Implementovat protokol `ErpImporter` (`connectors/base.py`): vlastnost
   `settings` a metodu `import_batch(batch, options) -> ImportOutcome`.
   Chyby, které stojí za opakování cyklu (systém ERP zrovna nelze spustit,
   chybí licence…), házet jako vlastní chybovou třídu konektoru (obdoba
   `PohodaError`) – sync engine pak nahlásí `retry_later`.
3. Přidat nastavení konektoru do `core/config.py` (zatím je tam
   `PohodaSettings`; až přibude druhý konektor, vybere se společný základ
   a typ nastavení se rozliší podle profilu).
4. V `__main__.py` vybrat konektor podle profilu a dosadit do `SyncEngine`.
5. Testy: unit testy sestavení i parsování odpovědi na fake CLI/API
   (viz `tests/test_datapack.py`, `test_importer.py`, `test_response.py`).

`core/` (`api`, `config`, `state`, `sync`, `updater`…) musí zůstat bez
závislosti na konkrétním ERP – jediný most vrstvy core ke konektoru je
protokol `ErpImporter`.

## English

ERP-specific code lives in `src/doklady_import/connectors/`;
`core/` (API client, config, state, sync engine, updater) is ERP-agnostic and
reaches a connector only through the `ErpImporter` protocol in
`connectors/base.py`.

To add a new accounting system:

1. Create `connectors/<erp>/` mirroring the responsibilities of
   `connectors/pohoda/`: building the import request from the claimed
   `Batch`, executing it (subprocess or API), parsing the per-item response
   correlated by the local UUID, and handling closed-accounting-period
   errors according to the profile's `PeriodPolicy`.
2. Implement `ErpImporter`: a `settings` property and
   `import_batch(batch, options) -> ImportOutcome`. Raise a connector error
   for transient failures – the sync engine reports them as `retry_later`.
3. Add the connector's settings to `core/config.py` and select the connector
   per profile in `__main__.py`.
4. Add unit tests with a fake CLI/API entry point (the Pohoda tests swap in
   a fake `ProcessRunner`, see `tests/test_importer.py`).
