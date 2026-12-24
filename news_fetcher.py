"""Latest news, RSS feeds, and Wall Street consensus fetcher."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import quote_plus

import feedparser
import requests
import yfinance as yf

import config
from chart_analyzer import is_kr_ticker, normalize_ticker

KR_FINANCE_RSS = [
    ("연합뉴스 경제", "https://www.yna.co.kr/rss/economy.xml"),
    ("매일경제 증권", "https://www.mk.co.kr/rss/50200011/"),
    ("매일경제 경제", "https://www.mk.co.kr/rss/30100041/"),
]


def fetch_google_news_rss(query: str, lang: str = "ko", limit: int = 8) -> list[dict[str, str]]:
    """Fetch recent news headlines from Google News RSS without an API key."""
    if lang == "ko":
        hl, gl, ceid = "ko", "KR", "KR:ko"
    else:
        hl, gl, ceid = "en-US", "US", "US:en"

    url = (
        f"https://news.google.com/rss/search?q={quote_plus(query)}"
        f"&hl={hl}&gl={gl}&ceid={ceid}"
    )
    feed = feedparser.parse(url)
    return [
        {
            "title": entry.get("title", ""),
            "published": entry.get("published", ""),
            "link": entry.get("link", ""),
        }
        for entry in feed.entries[:limit]
    ]


def fetch_kr_market_rss(limit_per_feed: int = 5) -> list[dict[str, Any]]:
    """Fetch Korean financial news headlines via public RSS feeds."""
    collected: list[dict[str, Any]] = []
    for source_name, url in KR_FINANCE_RSS:
        try:
            feed = feedparser.parse(url)
            articles = [
                {
                    "title": e.get("title", ""),
                    "published": e.get("published", ""),
                    "link": e.get("link", ""),
                }
                for e in feed.entries[:limit_per_feed]
            ]
            collected.append({"source": source_name, "articles": articles})
        except Exception as exc:
            collected.append({"source": source_name, "error": str(exc)})
    return collected


def fetch_yf_ticker_intel(ticker: str, news_limit: int = 8) -> dict[str, Any]:
    """Fetch ticker news, analyst price targets, recommendations, and earnings dates via yfinance."""
    if is_kr_ticker(ticker):
        return {"note": "한국 6자리 종목코드는 Google/Naver 뉴스 경로 사용"}

    t = yf.Ticker(ticker)
    intel: dict[str, Any] = {}

    try:
        raw_news = t.news or []
        parsed_news = []
        for item in raw_news[:news_limit]:
            content = item.get("content", item)
            title = content.get("title") or item.get("title", "")
            pub_date = content.get("pubDate") or item.get("providerPublishTime", "")
            provider = (
                content.get("provider", {}).get("displayName")
                if isinstance(content.get("provider"), dict)
                else item.get("publisher", "")
            )
            parsed_news.append(
                {
                    "title": title,
                    "provider": provider,
                    "published": str(pub_date),
                }
            )
        intel["yfinance_news"] = parsed_news
    except Exception as exc:
        intel["yfinance_news_error"] = str(exc)

    try:
        targets = t.analyst_price_targets
        if isinstance(targets, dict) and targets:
            intel["analyst_price_targets"] = targets
    except Exception:
        pass

    try:
        recs = t.recommendations
        if recs is not None and not recs.empty:
            intel["recommendations_summary"] = recs.head(3).to_dict(orient="records")
    except Exception:
        pass

    try:
        cal = t.calendar
        if isinstance(cal, dict) and cal:
            intel["calendar"] = {k: str(v) for k, v in cal.items()}
    except Exception:
        pass

    return intel


def fetch_finnhub_news(ticker: str) -> dict[str, Any]:
    """Fetch company news and recommendation trends via Finnhub API if key is set."""
    if not config.FINNHUB_API_KEY or is_kr_ticker(ticker):
        return {}

    now_kst = config.kst_now()
    today = now_kst.strftime("%Y-%m-%d")
    week_ago = (now_kst - timedelta(days=7)).strftime("%Y-%m-%d")
    base = "https://finnhub.io/api/v1"
    out: dict[str, Any] = {}
    try:
        r_news = requests.get(
            f"{base}/company-news",
            params={
                "symbol": ticker,
                "from": week_ago,
                "to": today,
                "token": config.FINNHUB_API_KEY,
            },
            timeout=15,
        )
        if r_news.ok:
            out["finnhub_news"] = [
                {"headline": x.get("headline"), "source": x.get("source")}
                for x in r_news.json()[:8]
            ]
        r_rec = requests.get(
            f"{base}/stock/recommendation",
            params={"symbol": ticker, "token": config.FINNHUB_API_KEY},
            timeout=15,
        )
        if r_rec.ok:
            out["finnhub_recommendations"] = r_rec.json()[:2]
    except Exception as exc:
        out["finnhub_error"] = str(exc)
    return out


def fetch_alphavantage_sentiment(ticker: str) -> dict[str, Any]:
    """Fetch company overview fundamentals via Alpha Vantage free tier if key is set."""
    if not config.ALPHAVANTAGE_API_KEY or is_kr_ticker(ticker):
        return {}

    try:
        resp = requests.get(
            "https://www.alphavantage.co/query",
            params={
                "function": "OVERVIEW",
                "symbol": ticker,
                "apikey": config.ALPHAVANTAGE_API_KEY,
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        if "Symbol" not in data:
            return {}
        return {
            "alphavantage_fundamentals": {
                "PER": data.get("PERatio"),
                "Forward_PE": data.get("ForwardPE"),
                "PEG": data.get("PEG Ratio") or data.get("PEGRatio"),
                "EPS": data.get("EPS"),
                "ProfitMargin": data.get("ProfitMargin"),
                "TargetPrice": data.get("AnalystTargetPrice"),
            }
        }
    except Exception as exc:
        return {"alphavantage_error": str(exc)}


def fetch_naver_news(query: str, limit: int = 8) -> list[dict[str, str]]:
    """Fetch Korean news via Naver Open API if client credentials are set."""
    if not (config.NAVER_CLIENT_ID and config.NAVER_CLIENT_SECRET):
        return []

    headers = {
        "X-Naver-Client-Id": config.NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": config.NAVER_CLIENT_SECRET,
    }
    resp = requests.get(
        "https://openapi.naver.com/v1/search/news.json",
        headers=headers,
        params={"query": query, "display": limit, "sort": "date"},
        timeout=15,
    )
    resp.raise_for_status()
    return [
        {
            "title": item.get("title", "").replace("<b>", "").replace("</b>", ""),
            "pubDate": item.get("pubDate", ""),
            "link": item.get("originallink") or item.get("link", ""),
        }
        for item in resp.json().get("items", [])
    ]


def fetch_ai_industry_pulse(limit_per_query: int = 4) -> dict[str, Any]:
    """Collect AI industry tailwinds (expectations) and headwinds (concerns/risks)."""
    tailwind_queries = [
        ("en", "AI data center capex infrastructure demand"),
        ("ko", "AI 데이터센터 반도체 수요 HBM 투자 확대"),
    ]
    headwind_queries = [
        ("en", "AI bubble valuation capex ROI risk credit"),
        ("en", "AI semiconductor export control China regulation"),
        ("ko", "AI 거품 버블 수익성 우려 반도체 수출 규제"),
    ]

    expectations: list[dict[str, str]] = []
    concerns: list[dict[str, str]] = []

    for lang, q in tailwind_queries:
        try:
            expectations.extend(fetch_google_news_rss(q, lang=lang, limit=limit_per_query))
        except Exception:
            pass

    for lang, q in headwind_queries:
        try:
            concerns.extend(fetch_google_news_rss(q, lang=lang, limit=limit_per_query))
        except Exception:
            pass

    return {
        "expectations": expectations,
        "concerns": concerns,
    }


def collect_news_bundle(
    tickers: list[str],
    keywords: list[str],
    ticker_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Collect news across yfinance, Google News RSS, KR RSS, and optional APIs."""
    name_map = ticker_names or {}
    ticker_intel: dict[str, Any] = {}
    for t in tickers:
        clean = normalize_ticker(t)
        if not clean:
            continue
        item = fetch_yf_ticker_intel(clean)
        is_kr = is_kr_ticker(clean)
        lang = "ko" if is_kr else "en"
        search_query = name_map.get(clean, clean) if is_kr else clean
        item["google_news"] = fetch_google_news_rss(search_query, lang=lang, limit=6)
        item.update(fetch_finnhub_news(clean))
        item.update(fetch_alphavantage_sentiment(clean))
        if config.NAVER_CLIENT_ID and config.NAVER_CLIENT_SECRET:
            item["naver_news"] = fetch_naver_news(search_query, limit=6)
        ticker_intel[clean] = item

    keyword_news: dict[str, Any] = {}
    for kw in keywords:
        clean_kw = kw.strip()
        if not clean_kw:
            continue
        is_korean = any("\uac00" <= ch <= "\ud7a3" for ch in clean_kw)
        kw_entry: dict[str, Any] = {
            "google_news": fetch_google_news_rss(clean_kw, lang="ko" if is_korean else "en", limit=6)
        }
        if is_korean and config.NAVER_CLIENT_ID and config.NAVER_CLIENT_SECRET:
            kw_entry["naver_news"] = fetch_naver_news(clean_kw, limit=6)
        keyword_news[clean_kw] = kw_entry

    return {
        "tickers": ticker_intel,
        "keywords": keyword_news,
        "ai_pulse": fetch_ai_industry_pulse(limit_per_query=4),
        "kr_market_rss": fetch_kr_market_rss(limit_per_feed=5),
    }
