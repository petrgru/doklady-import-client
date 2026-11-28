# Server API kontrakt / Server API contract

`openapi.json` je **veřejná část** API serveru Doklady Import – endpointy pro
ERP konektory (tag `erp-connector`): dávkový odběr schválených dokladů,
hlášení výsledků importu, heartbeat a stav připojení. Tento repozitář jimi
komunikuje s serverem a může je použít i jakákoliv třetí integrace.

Soubor se **neupravuje ručně**. Pokaždé, když se na serverovém (soukromém)
repozi­táři `petrgru/doklady-import` změní API, workflow `publish-api`
vygeneruje aktuální kontrakt ze `FastAPI` aplikace a pushne ho sem
(commit `sync: server API contract from …`). Workflow `server-api.yml`
v tomto repozitáři kontrakt ověří (`openapi-spec-validator`) a kontroluje,
že endpointy, které klient volá, v kontraktu zůstaly.

---

`openapi.json` is the **public part** of the Doklady Import server API –
the ERP-connector endpoints (tag `erp-connector`): claiming batches of
approved documents, reporting import results, heartbeat and connection
status. The Windows connector talks to these endpoints, and any third-party
ERP integration can use them too.

The file is **not edited by hand**. Whenever the API changes in the private
server repository `petrgru/doklady-import`, its `publish-api` workflow
regenerates the contract from the FastAPI application and pushes it here
(commit `sync: server API contract from …`). The `server-api.yml` workflow
in this repository validates the contract with `openapi-spec-validator`
and checks that the endpoints the client calls are still present.
