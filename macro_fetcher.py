"""Macroeconomic data fetcher (US FRED + Market proxies + optional BOK ECOS)."""

from __future__ import annotations

import io
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pandas as pd
import requests
import yfinance as yf

import config

FRED_SERIES = [
    ("DGS10", "미 국채 10년물 금리 (%)", "level"),
    ("DGS2", "미 국채 2년물 금리 (%)", "level"),
    ("T10Y2Y", "10Y-2Y 장단기 금리차 (%p)", "level"),
    ("FEDFUNDS", "연준 기준금리 (EFFR, %)", "level"),
    ("RRPONTSYD", "연준 역레포(RRP) 잔액 (십억$)", "level"),
    ("WALCL", "연준 총자산 (백만$)", "level"),
    ("M2SL", "미국 M2 통화량 (십억$)", "yoy"),
    ("CPIAUCSL", "미국 CPI (전년비 YoY %)", "yoy"),
    ("PCEPILFE", "미국 근원 PCE (전년비 YoY %)", "yoy"),
    ("UNRATE", "미국 실업률 (%)", "level"),
    ("BAMLH0A0HYM2", "하이일드 스프레드 (%p)", "level"),
]

MARKET_PROXIES = [
    ("DX-Y.NYB", "달러 인덱스 (DXY)"),
    ("KRW=X", "원/달러 환율"),
    ("^VIX", "VIX 공포지수"),
    ("CL=F", "WTI 원유 선물"),
    ("GC=F", "금 선물"),
    ("HG=F", "구리 선물"),
    ("^SOX", "필라델피아 반도체"),
    ("^NDX", "나스닥 100"),
    ("^GSPC", "S&P 500"),
    ("^KS11", "코스피 (KOSPI)"),
    ("^KQ11", "코스닥 (KOSDAQ)"),
]


def _fetch_fred_series_api(series_id: str, limit: int = 24) -> pd.Series:
    url = "https://api.stlouisfed.org/fred/series/observations"
    params = {
        "series_id": series_id,
        "api_key": config.FRED_API_KEY,
        "file_type": "json",
        "sort_order": "desc",
        "limit": limit,
    }
    resp = requests.get(url, params=params, headers=config.REQUEST_HEADERS, timeout=15)
    resp.raise_for_status()
    obs = resp.json().get("observations", [])
    rows = []
    for item in obs:
        val = item.get("value", ".")
        if val not in (".", "", None):
            rows.append((pd.to_datetime(item["date"]), float(val)))
    if not rows:
        return pd.Series(dtype=float)
    return pd.Series(dict(rows)).sort_index()


def _fetch_fred_series_csv(series_id: str, session: requests.Session | None = None) -> pd.Series:
    start_date = (config.kst_now() - timedelta(days=540)).strftime("%Y-%m-%d")
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}&cosd={start_date}"
    client = session or requests.Session()
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = client.get(url, timeout=20)
            resp.raise_for_status()
            df = pd.read_csv(io.StringIO(resp.text))
            date_col = df.columns[0]
            val_col = df.columns[1]
            df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
            df = df.dropna(subset=[val_col])
            if df.empty:
                return pd.Series(dtype=float)
            df[date_col] = pd.to_datetime(df[date_col])
            return df.set_index(date_col)[val_col].sort_index()
        except Exception as exc:
            last_exc = exc
            time.sleep(0.5 * (attempt + 1))
    raise last_exc or RuntimeError("FRED CSV fetch failed")


def _fetch_one_fred_item(spec: tuple[str, str, str], session: requests.Session) -> dict[str, Any]:
    series_id, label, calc_mode = spec
    try:
        s = (
            _fetch_fred_series_api(series_id)
            if config.FRED_API_KEY
            else _fetch_fred_series_csv(series_id, session=session)
        )
        if s.empty:
            return {"id": series_id, "label": label, "error": "데이터 없음"}

        latest_date = str(s.index[-1])[:10]
        latest_val = float(s.iloc[-1])
        prev_val = float(s.iloc[-2]) if len(s) >= 2 else None

        entry: dict[str, Any] = {
            "id": series_id,
            "label": label,
            "date": latest_date,
            "value": round(latest_val, 3),
            "prev_value": round(prev_val, 3) if prev_val is not None else None,
        }
        if prev_val is not None:
            entry["diff"] = round(latest_val - prev_val, 3)

        if calc_mode == "yoy" and len(s) >= 13:
            year_ago_val = float(s.iloc[-13])
            if year_ago_val > 0:
                yoy_pct = ((latest_val / year_ago_val) - 1) * 100
                entry["yoy_pct"] = round(yoy_pct, 2)
        return entry
    except Exception as exc:
        return {"id": series_id, "label": label, "error": str(exc)}


def fetch_fred_macro() -> dict[str, Any]:
    """Fetch key US macro indicators via FRED API (if key set) or keyless CSV."""
    source = "FRED Official API" if config.FRED_API_KEY else "FRED Keyless CSV"
    items: list[dict[str, Any]] = []
    with requests.Session() as session:
        for spec in FRED_SERIES:
            items.append(_fetch_one_fred_item(spec, session))
            time.sleep(0.25)
    return {"source": source, "indicators": items}


def _fetch_one_proxy(spec: tuple[str, str]) -> dict[str, Any]:
    symbol, label = spec
    try:
        hist = yf.Ticker(symbol).history(period="1mo", interval="1d", auto_adjust=True)
        if hist.empty or len(hist) < 2:
            return {"symbol": symbol, "label": label, "error": "데이터 없음"}
        close = hist["Close"].dropna().astype(float)
        if len(close) < 2:
            return {"symbol": symbol, "label": label, "error": "유효 데이터 부족"}
        last_val = float(close.iloc[-1])
        prev_val = float(close.iloc[-2])
        chg_1d = ((last_val / prev_val) - 1) * 100
        chg_5d = ((last_val / float(close.iloc[-6])) - 1) * 100 if len(close) >= 6 else None
        return {
            "symbol": symbol,
            "label": label,
            "date": str(hist.index[-1])[:10],
            "value": round(last_val, 2),
            "chg_1d_pct": round(chg_1d, 2),
            "chg_5d_pct": round(chg_5d, 2) if chg_5d is not None else None,
        }
    except Exception as exc:
        return {"symbol": symbol, "label": label, "error": str(exc)}


def fetch_market_proxies() -> list[dict[str, Any]]:
    """Fetch real-time market macro benchmarks via yfinance."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(_fetch_one_proxy, MARKET_PROXIES))


def fetch_bok_ecos() -> dict[str, Any]:
    """Fetch Korean macro data via BOK ECOS API when ECOS_API_KEY is configured."""
    if not config.ECOS_API_KEY:
        return {
            "status": "skipped",
            "note": "ECOS_API_KEY 미설정 (한국 주요 지수/환율은 yfinance 시장 지표로 대체 수집됨)",
        }

    queries = [
        ("722Y001", "M", "0101000", "한국은행 기준금리 (%)"),
        ("817Y002", "D", "010200000", "국고채 3년물 금리 (%)"),
        ("817Y002", "D", "010210000", "국고채 10년물 금리 (%)"),
    ]
    end_dt = config.kst_now()
    start_dt = end_dt - timedelta(days=180)
    items: list[dict[str, Any]] = []

    for stat_code, cycle, item_code, label in queries:
        s_str = start_dt.strftime("%Y%m") if cycle == "M" else start_dt.strftime("%Y%m%d")
        e_str = end_dt.strftime("%Y%m") if cycle == "M" else end_dt.strftime("%Y%m%d")
        url = (
            f"https://ecos.bok.or.kr/api/StatisticSearch/{config.ECOS_API_KEY}/json/kr/1/300/"
            f"{stat_code}/{cycle}/{s_str}/{e_str}/{item_code}"
        )
        try:
            resp = requests.get(url, headers=config.REQUEST_HEADERS, timeout=15)
            resp.raise_for_status()
            rows = resp.json().get("StatisticSearch", {}).get("row", [])
            if not rows:
                items.append({"label": label, "error": "응답 데이터 없음"})
                continue
            latest = rows[-1]
            items.append(
                {
                    "label": label,
                    "time": latest.get("TIME"),
                    "value": latest.get("DATA_VALUE"),
                }
            )
        except Exception as exc:
            items.append({"label": label, "error": str(exc)})

    return {"status": "ok", "source": "BOK ECOS API", "indicators": items}


def collect_macro_snapshot() -> dict[str, Any]:
    """Collect full US + Global + Korea macro snapshot."""
    return {
        "us_fred": fetch_fred_macro(),
        "market_proxies": fetch_market_proxies(),
        "korea_ecos": fetch_bok_ecos(),
    }
