#!/usr/bin/env python3
"""Weekly check of the Premier Energy standard ("universal") household price, low voltage.

Reads two public pages and writes site/data/tariff.json. The price changes only when both
pages agree on a new value; otherwise the old price is kept and the status says why.
Standard library only.
"""
import datetime as dt
import html
import json
import os
import re
import ssl
import sys
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ.get("SITE_DATA_DIR", HERE / "site" / "data")) / "tariff.json"
TZ = ZoneInfo("Europe/Chisinau")
UA = "Mozilla/5.0 (compatible; energy-dashboard tariff check; weekly)"
REGULATED = "https://premierenergy.md/legislatie-si-reglementare/preturi-reglementate-in-vigoare/"
DIFFERENTIATED_RU = "https://premierenergy.md/ru/informatii-privind-preturile-diferentiate-ru/"
# first known price; used when no tariff.json exists yet
SEED = {"price": 4.58, "from": "2026-11-27"}


def tls():
    """python.org builds on macOS ship without CA certificates; fall back to the system bundle."""
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats().get("x509_ca") and Path("/etc/ssl/cert.pem").exists():
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def page_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30, context=tls()) as r:
        raw = r.read().decode("utf-8", "replace")
    raw = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def price_regulated(text):
    """Low-voltage price in the 'serviciului universal' paragraph, bani/kWh -> MDL."""
    i = text.find("serviciului universal")
    if i < 0:
        return None
    m = re.search(r"joas[ăa] tensiune \(0,4 kV\)\s*[–-]\s*(\d{3,4}) bani/kWh", text[i:i + 1500])
    return int(m.group(1)) / 100 if m else None


def price_ru(text):
    m = re.search(r"универсальная \(обычная\) цена.{0,200}?составляет (\d{3,4}) бань/кВт", text)
    return int(m.group(1)) / 100 if m else None


def main():
    now = dt.datetime.now(TZ)
    old = json.loads(OUT.read_text()) if OUT.exists() else {"history": [dict(SEED)]}
    history = old.get("history") or [dict(SEED)]
    current = history[-1]["price"]

    found, errors = {}, []
    for name, url, parse in (("regulated", REGULATED, price_regulated), ("ru", DIFFERENTIATED_RU, price_ru)):
        try:
            p = parse(page_text(url))
            if p is None or not 1.0 <= p <= 15.0:
                errors.append(f"{name}: price not found")
            else:
                found[name] = p
        except Exception as e:          # network or site failure must not lose the old price
            errors.append(f"{name}: {type(e).__name__}")

    if len(found) == 2 and len(set(found.values())) == 1:
        price = found["regulated"]
        status = "ok"
        if abs(price - current) > 0.001:
            history.append({"price": price, "from": now.date().isoformat()})
            status = "changed"
    elif len(found) == 2:
        status = "sources_disagree"
    elif len(found) == 1 and abs(next(iter(found.values())) - current) < 0.001:
        status = "ok_one_source"
    else:
        status = "check_failed"

    out = {
        "price": history[-1]["price"], "currency": "MDL", "unit": "kWh",
        "name": "Premier Energy, универсальная (обычная) цена, низкое напряжение 0,4 кВ",
        "history": history,
        "checked": now.isoformat(timespec="seconds"),
        "last_ok": now.isoformat(timespec="seconds") if status in ("ok", "changed", "ok_one_source") else old.get("last_ok"),
        "status": status, "found": found, "errors": errors,
        "sources": [REGULATED, DIFFERENTIATED_RU],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(status, out["price"], found, errors)
    if status in ("check_failed", "sources_disagree"):
        sys.exit(2)                     # lets the scheduler show the run as failed


if __name__ == "__main__":
    main()
