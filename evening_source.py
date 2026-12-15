"""Prospective evening policy. No changes to LOCKED predictions or model weights."""
import datetime as dt
import re
import urllib.error
from zoneinfo import ZoneInfo

BASIS = "NAVER_KRX_21H_CLOSING_PRICE_V1"
KST = ZoneInfo("Asia/Seoul")
ROOT = "https://stock.naver.com/api/stockSecurity/investor-trend/v2/domestic/"


def alternate(ticker, paged):
    if not re.fullmatch(r"[0-9A-Z]{6}", ticker):
        raise ValueError("bad ticker")
    return ROOT + ticker + ("/paged?exchangeType=krx&size=200&index=0" if paged
                            else "?exchangeType=krx&size=40")


def was_404(exc):
    cause = exc if isinstance(exc, urllib.error.HTTPError) else exc.__cause__
    return isinstance(cause, urllib.error.HTTPError) and cause.code == 404


def check_alternate(payload, ticker, day):
    # No legacy, combined or NXT fields. A bad row cannot be replaced by day 21.
    rows = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or len(rows) < 20:
        raise ValueError("fallback: fewer than 20 rows")
    previous = None
    for row in rows[:20]:
        if not isinstance(row, dict) or row.get("itemCode", ticker) != ticker:
            raise ValueError("fallback: ticker mismatch")
        d = row.get("localTradedAt")
        if not isinstance(d, str) or dt.date.fromisoformat(d).isoformat() != d:
            raise ValueError("fallback: invalid date")
        if (previous is None and d != day) or (previous and d >= previous):
            raise ValueError("fallback: stale, duplicate or unordered date")
        previous = d
        krx = row.get("krx")
        if not isinstance(krx, dict):
            raise ValueError("fallback: missing KRX")
        for field in ("closingPrice","tradingVolume","foreignNetVolume","organizationNetVolume"):
            raw = krx.get(field)
            if not re.fullmatch(r"[+-]?[0-9]+", str(raw)):
                raise ValueError("fallback: invalid " + field)
            if field in ("closingPrice","tradingVolume") and int(raw) <= 0:
                raise ValueError("fallback: nonpositive " + field)


def window_day(now):
    local = now.astimezone(KST)
    if local.hour != 21 or local.weekday() >= 5:
        raise RuntimeError("fallback outside evening window")
    return local.date().isoformat()
