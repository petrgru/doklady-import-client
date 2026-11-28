# Doklady Import – konektor do Pohody (Windows tray klient)

Klient stáhne schválené doklady (faktury přijaté + dodavatele) ze serveru
**[Doklady Import](https://github.com/petrgru/doklady-import)** a naimportuje
je do lokální **Pohody** přes souborový XML import (`Pohoda.exe /XML`). Běží na
pozadí v system tray, ovládá se celý z desktopového nastavení.

Stažený instalátor i spustitelný soubor jsou **podepsané** – Free code signing
provided by [SignPath.io](https://signpath.org), certificate by
[SignPath Foundation](https://signpath.org)
([zásady podepisování](docs/code-signing-policy.md)).

## Stažení a instalace

Nejnovější verze: [Releases](../../releases) – stáhněte
`DokladyImport-Setup-<verze>.exe` a spusťte. Klient se umí aktualizovat sám
(controla GitHub Releases, kontrola SHA‑256, tichá reinstalace).

## Provoz

```bat
DokladyImport.exe --run         ; tray aplikace (výchozí)
DokladyImport.exe --once        ; jeden synchronizační cyklus (planovač)
DokladyImport.exe --configure   ; jen okno nastavení
DokladyImport.exe --check-update
```

V nastavení se pro každou firmu (profil = jeden API klíč na serveru) vyplní:

| Položka | Význam |
|---|---|
| Server | výchozí testovací instance `https://doklady.kube.sspu-opava.cz` |
| API klíč | firemní klíč ze stránky ERP connector (uložený v Windows keyring) |
| Interval | jak často se kontroluje dávka (doporučeno 60 s) |
| Databáze firmy | cesta k souboru/adresáři databáze Pohody (`/db:` parametr) |
| Přelom období | `keep` (chyba) / `retry_later` (bez pokusu) / `shift_open` (přepsat KH na dnešek) |

Pohoda smí být spuštěná – import běží jako druhá instance v pozadí
(potřebuje volnou concurrent licenci; při vyčerpání licencí se vše nahlásí
jako „zkusit později“, tedy bez sparovaného pokusu).

## Dávka

1. `GET /erp-connector/pending-batch` – server claimne doklady (watchdog je po 5 min vrátí).
2. Stáhne se PDF příloha do složky příloh (podle roku/měsíce).
3. Sestaví se jeden `dataPack` XML (nejprve `addressBook`, pak `invoice`
   typu `receivedInvoice`), každý `dataPackItem` nese lokální UUID.
4. `Pohoda.exe /XML import.xml /db:...` → odpověď se parsuje per-item.
5. `POST /erp-connector/sync-results` – `synced` / `error` / `retry_later`
   (+ `effective_kh_date` při posunu období).

Veřejný kontrakt serveru: [`server-api/openapi.json`](server-api/openapi.json)
(synchronizovaný automaticky ze serverového repozitáře).

## Vývoj

```bash
uv sync
uv run pybabel compile -d src/doklady_import/locales -D doklady_client
uv run ruff check .
uv run mypy
uv run pytest
```

Build EXE (Windows, viz `.github/workflows/build-client.yml`):

```bash
uv run pyinstaller packaging/DokladyImport.spec --noconfirm
ISCC.exe /DMyAppVersion=0.1.0 packaging/setup.iss
```

Kód je připravený na další ERP systémy – účetní systém se připojuje jako
balíček ve `src/doklady_import/connectors/`, návod najdete v
[docs/connectors.md](docs/connectors.md).

---

# Doklady Import – Pohoda connector (Windows tray client, English summary)

The client pulls approved documents (received invoices + suppliers) from the
**[Doklady Import](https://github.com/petrgru/doklady-import)** server and
imports them into a local **Pohoda** ERP through the file-based XML import
(`Pohoda.exe /XML`). It runs in the system tray and is configured entirely
from its desktop dialog. Release binaries are code signed – free code signing
provided by [SignPath.io](https://signpath.org), certificate by
[SignPath Foundation](https://signpath.org).

* **Download:** latest [Release](../../releases) → `DokladyImport-Setup-<version>.exe`;
  the client self-updates (GitHub Releases, SHA‑256 verified, silent reinstall).
* **CLI:** `--run` (tray, default), `--once` (single cycle, e.g. Task Scheduler),
  `--configure`, `--check-update`.
* **Flow:** claim a batch (`GET /erp-connector/pending-batch`) → download PDF
  attachments per year/month → build one `dataPack` XML (address book, then
  received invoices, per-item local UUIDs) → run `Pohoda.exe /XML`
  (`/db:` points at the company database; a second instance needs a free
  concurrent licence – exhaustion is reported as *retry later*) → report
  results (`POST /erp-connector/sync-results`, including
  `effective_kh_date` when the accounting date was shifted into the open
  period).
* **Server contract:** [`server-api/openapi.json`](server-api/openapi.json)
  (auto-synced from the server repository).
* **Development:** `uv sync`, compile translations with
  `pybabel`, then `ruff`/`mypy`/`pytest`; the ERP layer is pluggable via
  `src/doklady_import/connectors/` (see
  [docs/connectors.md](docs/connectors.md)).

MIT licensed – see [LICENSE](LICENSE).

Binárky pro release: Releases – ověřeno `Get-AuthenticodeSignature` (publisher SignPath Foundation).
