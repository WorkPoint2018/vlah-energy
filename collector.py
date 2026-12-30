#!/usr/bin/env python3
"""Collect Constantin Vlah station data from the Deye Cloud OpenAPI into site/data/.

Read-only: only /account/*, /station/list, /station/latest, /station/history are called.
Standard library only, so it runs unchanged on a Mac (launchd) or in GitHub Actions.

Credentials come from environment variables, or from a JSON file named by DEYE_CONFIG:
  DEYE_APP_ID, DEYE_APP_SECRET     from developer.deyecloud.com -> Application
  DEYE_EMAIL                       Deye Cloud login e-mail
  DEYE_PASSWORD_SHA256             sha256 (hex, lowercase) of the Deye Cloud password
  DEYE_STATION_ID                  default 62476857 (Constantin Vlah)
  DEYE_BASE                        default https://eu1-developer.deyecloud.com/v1.0
  DEYE_COMPANY_ID                  optional, business account id (auto-detected if absent)

Usage:
  collector.py              regular run: now, today curve, this month, this year
  collector.py --backfill   also every month since the station started
"""
import datetime as dt
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ.get("SITE_DATA_DIR", HERE / "site" / "data"))
TZ = ZoneInfo("Europe/Chisinau")
KEYS = ("gen", "cons", "buy", "sell", "chg", "dis")
FIELDS = {"gen": "generationValue", "cons": "consumptionValue", "buy": "purchaseValue",
          "sell": "gridValue", "chg": "chargeValue", "dis": "dischargeValue"}


def tls():
    """python.org builds on macOS ship without CA certificates; fall back to the system bundle."""
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats().get("x509_ca") and Path("/etc/ssl/cert.pem").exists():
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def load_config():
    cfg = {}
    path = os.environ.get("DEYE_CONFIG")
    if path and Path(path).exists():
        cfg.update(json.loads(Path(path).read_text()))
    for k in ("DEYE_APP_ID", "DEYE_APP_SECRET", "DEYE_EMAIL", "DEYE_PASSWORD_SHA256",
              "DEYE_STATION_ID", "DEYE_BASE", "DEYE_COMPANY_ID"):
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    cfg.setdefault("DEYE_STATION_ID", "62476857")
    cfg.setdefault("DEYE_BASE", "https://eu1-developer.deyecloud.com/v1.0")
    missing = [k for k in ("DEYE_APP_ID", "DEYE_APP_SECRET", "DEYE_EMAIL", "DEYE_PASSWORD_SHA256")
               if not cfg.get(k)]
    if missing:
        sys.exit("Missing credentials: " + ", ".join(missing))
    return cfg


class Api:
    def __init__(self, cfg):
        self.cfg = cfg
        self.base = cfg["DEYE_BASE"].rstrip("/")
        self.token = None

    def _post(self, path, body, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(),
                                     headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30, context=tls()) as r:
                data = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{path}: HTTP {e.code}") from None
        if not data.get("success", False):
            # never echo the request: it can hold the secret
            raise RuntimeError(f"{path}: {data.get('code')} {data.get('msg')}")
        return data

    def login(self, company_id=None):
        body = {"appSecret": self.cfg["DEYE_APP_SECRET"], "email": self.cfg["DEYE_EMAIL"],
                "password": self.cfg["DEYE_PASSWORD_SHA256"].lower()}
        if company_id:
            body["companyId"] = int(company_id)
        data = self._post("/account/token?appId=" + self.cfg["DEYE_APP_ID"], body, auth=False)
        self.token = data["accessToken"].removeprefix("Bearer ").strip()

    def has_station(self, sid):
        data = self._post("/station/list", {"page": 1, "size": 200})
        return next((s for s in data.get("stationList") or [] if str(s.get("id")) == str(sid)), None)

    def connect(self):
        """Log in; a business account's stations need a token issued with its companyId."""
        sid = self.cfg["DEYE_STATION_ID"]
        self.login(self.cfg.get("DEYE_COMPANY_ID"))
        st = self.has_station(sid)
        if st or self.cfg.get("DEYE_COMPANY_ID"):
            return st
        for org in self._post("/account/info", {}).get("orgInfoList") or []:
            self.login(org.get("companyId"))
            st = self.has_station(sid)
            if st:
                return st
        return None

    def history(self, granularity, start, end=None):
        body = {"stationId": int(self.cfg["DEYE_STATION_ID"]), "granularity": granularity, "startAt": start}
        if end:
            body["endAt"] = end
        return self._post("/station/history", body).get("stationDataItems") or []

    def frames(self, day):
        """Power readings for one local day. The API is picky about the request shape, so try the known ones."""
        nxt = day + dt.timedelta(days=1)
        t0 = int(dt.datetime.combine(day, dt.time(), TZ).timestamp())
        sid = int(self.cfg["DEYE_STATION_ID"])
        tries = (
            ("frame+end", lambda: self.history(1, day.isoformat(), nxt.isoformat())),
            ("frame", lambda: self.history(1, day.isoformat())),
            ("power", lambda: self._post("/station/history/power", {"stationId": sid, "startTimestamp": t0,
                                                                     "endTimestamp": t0 + 86400}).get("stationDataItems") or []),
        )
        errors = []
        for name, call in tries:
            try:
                items = call()
            except RuntimeError as e:
                errors.append(f"{name}: {e}")
                continue
            if items:
                return name, items
            errors.append(f"{name}: empty")
        print("power curve", day, "unavailable;", " | ".join(errors))
        return None, []

    def latest(self):
        return self._post("/station/latest", {"stationId": int(self.cfg["DEYE_STATION_ID"])})


def num(v):
    return round(float(v), 2) if isinstance(v, (int, float)) else None


def row(item):
    return {k: num(item.get(f)) for k, f in FIELDS.items()}


def month_range(first, last):
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def main():
    backfill = "--backfill" in sys.argv
    cfg = load_config()
    api = Api(cfg)
    station = api.connect()
    if not station:
        sys.exit("Station %s is not visible to this account" % cfg["DEYE_STATION_ID"])

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "power").mkdir(exist_ok=True)
    path = OUT / "data.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    if data.get("source") != "deye_openapi":      # drop preview numbers on the first real run
        data = {}
        backfill = True
    days, months = data.setdefault("days", {}), data.setdefault("months", {})
    now = dt.datetime.now(TZ)
    today = now.date()

    started = today.replace(day=1)
    if backfill:
        try:
            started = dt.datetime.fromtimestamp(float(station.get("startOperatingTime")), TZ).date()
        except (TypeError, ValueError):
            started = today.replace(year=today.year - 1, day=1)

    # daily values, two requests per month (the API rejects a full 31-day month; end date excluded)
    first = started if backfill else (today - dt.timedelta(days=3)).replace(day=1)
    for y, m in month_range(first, today):
        mid = dt.date(y, m, 16)
        for start, end in ((dt.date(y, m, 1), mid), (mid, dt.date(y + (m == 12), m % 12 + 1, 1))):
            if start > today:
                continue
            # a range that runs into the future comes back empty, so stop at tomorrow, then at today
            items = []
            for stop in dict.fromkeys((min(end, today + dt.timedelta(days=1)), min(end, today))):
                if stop <= start:
                    continue
                try:
                    items = api.history(2, start.isoformat(), stop.isoformat())
                except RuntimeError as e:
                    print("days", start, stop, "failed:", e)
                    continue
                print("days", start, "->", stop, ":", len(items), "items")
                if items:
                    break
            for it in items:
                if it.get("year") and it.get("month") and it.get("day"):
                    d = dt.date(int(it["year"]), int(it["month"]), int(it["day"]))
                    if d <= today:
                        days[d.isoformat()] = row(it)

    # monthly values, one request per year
    for y in range(started.year if backfill else (today.year - (today.month == 1)), today.year + 1):
        for it in api.history(3, f"{y}-01", f"{y}-12"):
            if it.get("year") and it.get("month"):
                r = row(it)
                if any(r.values()):
                    months[f"{int(it['year'])}-{int(it['month']):02d}"] = r

    # power curve for today (and yesterday, so its evening is complete)
    for d in (today - dt.timedelta(days=1), today):
        how, frames = api.frames(d)
        curve = {"t": [], "gen": [], "cons": [], "soc": []}
        for it in frames:
            try:
                t = dt.datetime.fromtimestamp(float(it["timeStamp"]), TZ)
            except (KeyError, TypeError, ValueError):
                continue
            if t.date() != d:
                continue
            curve["t"].append(t.hour * 60 + t.minute)
            curve["gen"].append(num(it.get("generationPower")))
            curve["cons"].append(num(it.get("consumptionPower")))
            curve["soc"].append(num(it.get("batterySOC")))
        if curve["t"]:
            print("power curve", d, "via", how, len(curve["t"]), "points")
            (OUT / "power" / f"{d.isoformat()}.json").write_text(json.dumps(curve, separators=(",", ":")))
    data["power_days"] = sorted(p.stem for p in (OUT / "power").glob("*.json"))

    lt = api.latest()
    print("latest fields:", {k: v for k, v in lt.items() if isinstance(v, (int, float)) and not isinstance(v, bool)})
    # live fields seen on this station: generationPower, consumptionPower, wirePower (grid, + = buying),
    # batteryPower (+ = discharging), chargePower/dischargePower (only the active one), batterySOC
    wire, bat = lt.get("wirePower"), lt.get("batteryPower")
    pick = lambda a, b: num(a) if isinstance(a, (int, float)) else (num(b) if isinstance(b, (int, float)) else None)
    data["latest"] = {
        "time": lt.get("lastUpdateTime"),
        "solar_w": num(lt.get("generationPower")), "load_w": num(lt.get("consumptionPower")),
        "buy_w": pick(lt.get("purchasePower"), max(wire, 0) if isinstance(wire, (int, float)) else None),
        "sell_w": pick(lt.get("gridPower"), max(-wire, 0) if isinstance(wire, (int, float)) else None),
        "grid_w": num(wire),
        "charge_w": pick(lt.get("chargePower"), max(-bat, 0) if isinstance(bat, (int, float)) else None),
        "discharge_w": pick(lt.get("dischargePower"), max(bat, 0) if isinstance(bat, (int, float)) else None),
        "battery_w": num(bat), "soc": num(lt.get("batterySOC")),
    }
    data["station"] = {"name": station.get("name") or "Constantin Vlah",
                       "capacity_kwp": num(station.get("installedCapacity")),
                       "status": station.get("connectionStatus")}
    data["source"] = "deye_openapi"
    data["updated"] = now.isoformat(timespec="seconds")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    tmp.replace(path)
    print(f"ok: {len(days)} days, {len(months)} months, updated {data['updated']}")
    print("check today:", days.get(today.isoformat()), "| month:", months.get(today.isoformat()[:7]), "| now:", data["latest"])


if __name__ == "__main__":
    main()
