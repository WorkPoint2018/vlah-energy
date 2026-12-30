# Constantin Vlah — public energy page

Static page (`site/index.html`, Russian UI) that mirrors the Home Assistant Energy tab for the
Constantin Vlah station (Deye Cloud station id 62476857). No server code: two small Python
scripts (standard library only) write JSON files that the page reads.

| File | What it does | How often |
|---|---|---|
| `collector.py` | Reads the station from the Deye Cloud OpenAPI (read-only calls) into `site/data/data.json` and `site/data/power/<day>.json` | every 15–60 min |
| `tariff_check.py` | Reads the Premier Energy standard (universal, low voltage) price from two public pages into `site/data/tariff.json`; keeps the old price if a page fails or the two disagree | weekly |

## Credentials (never commit them)

`collector.py` needs four values, as environment variables or in a JSON file named by `DEYE_CONFIG`:
`DEYE_APP_ID`, `DEYE_APP_SECRET` (developer.deyecloud.com → Application), `DEYE_EMAIL`,
`DEYE_PASSWORD_SHA256` (sha256 hex of the Deye Cloud password; it works like the password for
this API, so treat it as one).

## Status (2026-12-30)

- `site/data/data.json` holds PREVIEW numbers read from the Deye Cloud charts (`"source":"preview"`);
  the first successful `collector.py` run replaces them and backfills the history.
- `collector.py` has not yet run against the live API (no app keys yet): field units and the
  business-account `companyId` path are unverified.
- Not published anywhere yet; hosting is undecided.

## Local preview

    python3 -m http.server 8765 --directory site
