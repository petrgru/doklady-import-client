# Zásady podepisování kódu / Code signing policy

## Česky

**Poskytovatel podpisu:** Free code signing provided by
[SignPath.io](https://signpath.io), certificate by
[SignPath Foundation](https://signpath.org).

### Co podepisujeme

Pouze binárky vydané z tohoto repozitáře přes GitHub Releases:

- `DokladyImport.exe` (portable)
- `DokladyImport-Setup-<verze>.exe` (Inno Setup instalátor)

### Jak binárky vznikají

Oba soubory builduje výhradně workflow `build-client.yml` na GitHub Actions
(`windows-latest`), a to pouze při push tagu `client-v*`. Žádné binárky
nejsou distribuovány z jiného zdroje než GitHub Releases tohoto repozitáře.
Soukromý klíč certifikátu drží SignPath (HSM); repozitář klíč nespravuje.

### Role týmu

| Role | Kdo | Pravidlo |
|---|---|---|
| Committers (přístup ke změnám kódu) | https://github.com/petrgru | jediný maintainer |
| Reviewers | https://github.com/petrgru | všechny external PR jsou zkontrolovány maintainerem před merge |
| Approvers (schvalují podpisové requesty) | https://github.com/petrgru | každý release je buildnut CI a stáhnut z artefaktu stejného workflow |

### Ochrana proti zneužití

- Podepisují se jen artefaky uploadnuté workflow `build-client.yml`
  ( signing request odkazuje na GitHub artifact a CI run).
- Release binárky jsou stažitelné jen z GitHub Releases tohoto repozitáře.

### Ochrana osobních údajů

Program nepřenáší žádné informace do jiných síťových systémů, pokud o to
uživatel výslovně nepožádá. Klient se serverem komunikuje pouze přes veřejné
API ([server-api/openapi.json](../server-api/openapi.json)); telefonii,
sledování ani odesílání uživatelských dat třetím stranám klient nedělá.

### Anglicky (for SignPath Foundation review)

**Signing provider:** Free code signing provided by SignPath.io, certificate
by SignPath Foundation.

We sign only `DokladyImport.exe` and `DokladyImport-Setup-<version>.exe`, and
only the binaries produced by this repository's `build-client.yml` GitHub
Actions workflow on `client-v*` tags (Windows runners). No binaries are
distributed from any other source than the GitHub Releases of this
repository.

- Author (commit access): https://github.com/petrgru
- Reviewers (external pull requests are reviewed before merge): https://github.com/petrgru
- Approvers (every signing request is initiated by the release workflow and
  reviewed by): https://github.com/petrgru

The private key is generated and held by SignPath on an HSM. The program will
not transfer any information to other networked systems unless specifically
requested by the user; the client only talks to the Doklady Import server
through the documented public API in `server-api/openapi.json`.
