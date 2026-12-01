# YEETUZ-X Dash

Et levende statusbrett som leser **live fra denne maskina**. Stdlib-only Python +
én HTML-fil, dark-amber YEETUZ-X-tema.

## Kjør

```bash
~/yeetuz-x-dash/start.sh            # http://localhost:8899/
~/yeetuz-x-dash/start.sh 9000       # annen port
```

Åpne `http://localhost:8899/` i nettleseren. Brettet re-skanner hver gang du laster
(og auto-refresh hvert 30. sek).

## Hva det leser

Per prosjekt henter det ekte signaler fra maskina:

- **mtime** – når mappa sist ble endret
- **git** – branch, siste commit, dirty/clean (der `.git` finnes)
- **bygg** – teller artefakter (f.eks. `dist/*.fap`, `build/*.bin`) via `build`-glob
- **port** – om tjenesten lytter akkurat nå (via `ss`)
- **deploy** – HTTP-ping av live-URL (valgfritt `deploy`-felt)

Status rulles opp til én tilstand: `live` (port oppe / deploy svarer) ·
`built` (artefakter finnes) · `active` (endret siste 7 dager) · `idle` · `missing`.

## Manifest

`manifest.json` styrer hva som løftes fram. Nøkkel = mappenavn under `~`. Felt:

```json
"flipper-rfscout": {
  "label": "RF Scout",
  "category": "Flipper FAPs",
  "tags": ["subghz","passive"],
  "note": "built+verified API 87.1",
  "build": "dist/*.fap",      // valgfritt – glob for byggartefakter
  "port": 8080,                // valgfritt – sjekk om porten lytter
  "deploy": "https://…"        // valgfritt – HTTP-ping
}
```

Alle mapper under `~` som **ikke** står i manifestet dukker opp automatisk under
**Ukategorisert** (med git/bygg-signaler), så ingenting gjemmes. `settings.ignore_dirs`
filtrerer bort XDG-mapper o.l.

## Arkitektur (design)

- **B – lokal live-server**: `http.server` på `127.0.0.1:8899`. `/` server HTML,
  `/api/status` re-skanner og returnerer JSON. Deploy-ping er trådet med timeout.
- **Manifest-drevet** kuratering + auto-discovery av resten.
- Kun Python-stdlib, ingen pakker, lav minnebruk (passer den RAM-sulten boksen).

## Tester

```sh
pip install pytest
pytest -q tests
```

Cache-TTL: `DASH_CACHE_TTL` (sekunder, standard 5). Lokal `manifest.json` brukes hvis den finnes, ellers `manifest.example.json`.
