"""Standalone 3-pillar market briefing data collector & Google Drive sync CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure UTF-8 console output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import chart_analyzer
import config
import google_sync
import macro_fetcher
import news_fetcher


def _load_local_portfolio_defaults() -> tuple[list[str], list[str], list[str]]:
    pf_path = config.BASE_DIR / "portfolio.json"
    if pf_path.exists():
        try:
            data = json.loads(pf_path.read_text(encoding="utf-8"))
            holdings = [
                chart_analyzer.normalize_ticker(str(x))
                for x in data.get("holdings", [])
                if str(x).strip()
            ]
            watchlist = [
                chart_analyzer.normalize_ticker(str(x))
                for x in data.get("watchlist", [])
                if str(x).strip()
            ]
            keywords = [str(x).strip() for x in data.get("keywords", []) if str(x).strip()]
            return holdings, watchlist, keywords
        except Exception:
            pass
    return (
        ["AAPL", "MSFT"],
        ["NVDA"],
        ["FOMC", "AI"],
    )


def _resolve_portfolio(skip_sheet: bool) -> tuple[list[str], list[str], list[str], str]:
    """Load portfolio from Google Sheets when configured, with local portfolio.json fallback."""
    if not skip_sheet and config.GOOGLE_SHEET_ID and google_sync.has_oauth_credentials():
        try:
            holdings, watchlist, keywords = google_sync.load_portfolio_from_sheet()
            if holdings or watchlist:
                if not keywords:
                    _, _, default_kw = _load_local_portfolio_defaults()
                    keywords = default_kw
                return holdings, watchlist, keywords, "Google Sheet"
            print("[WARN] Google Sheet가 비어 있어 로컬 portfolio.json 기본값을 사용합니다.", file=sys.stderr)
        except Exception as exc:
            print(
                f"[WARN] Google Sheet 조회 실패로 로컬 portfolio.json으로 대체합니다: {exc}",
                file=sys.stderr,
            )

    holdings, watchlist, keywords = _load_local_portfolio_defaults()
    return holdings, watchlist, keywords, "Local portfolio.json"


def _format_markdown(bundle: dict[str, Any]) -> str:
    holdings = bundle.get("holdings", [])
    watchlist = bundle.get("watchlist", [])
    keywords = bundle.get("keywords", [])
    holdings_set = set(holdings)
    watchlist_set = set(watchlist)

    lines: list[str] = []
    lines.append(f"# 📊 모닝 투자 전략 원천 데이터 ({bundle['generated_at']})")
    lines.append("")
    lines.append(f"- **포트폴리오 소스:** {bundle.get('portfolio_source', 'N/A')}")
    lines.append(f"- **보유종목:** {', '.join(holdings) if holdings else '없음'}")
    lines.append(f"- **관심종목:** {', '.join(watchlist) if watchlist else '없음'}")
    lines.append(f"- **모니터링 키워드:** {', '.join(keywords) if keywords else '없음'}")
    lines.append("")

    # 1. Charts
    lines.append("## 1. 📈 차트 & 기술적 분석 (일봉 기준)")
    charts = bundle.get("charts", [])
    if not charts:
        lines.append("- 요청된 종목 없음")
    for ch in charts:
        if "error" in ch:
            lines.append(f"### {ch['ticker']} — 오류: {ch['error']}")
            continue
        role_tag = (
            " [관심종목]"
            if ch["ticker"] in watchlist_set and ch["ticker"] not in holdings_set
            else (" [보유종목]" if ch["ticker"] in holdings_set else "")
        )
        ma = ch["moving_averages"]
        ind = ch["indicators"]
        lvl = ch["levels"]
        ret = ch["returns_pct"]
        intraday_tag = " 장중" if ch.get("is_intraday") else ""
        lines.append(f"### {ch['name']} (`{ch['ticker']}`, 기준일: {ch['last_date']}{intraday_tag}){role_tag}")
        lines.append(
            f"- **종가:** `{ch['close']}` | 등락률: 1일 `{ret['1d']}%`, 5일 `{ret['5d']}%`, "
            f"20일 `{ret['20d']}%`, 60일 `{ret['60d']}%`"
        )
        lines.append(
            f"- **이평선:** {ma['alignment']} | 5일 `{ma['sma5']}`, 20일 `{ma['sma20']}` "
            f"(이격 `{ma['disparity_20d_pct']}%`), 60일 `{ma['sma60']}`, 120일 `{ma['sma120']}`, 200일 `{ma['sma200']}`"
        )
        vol_line = (
            f"거래량(직전 마감일 기준 20일 평균 대비) `{ind['volume_vs_20d_avg']}x` "
            f"(금일 장중 누적 `{ind['intraday_volume_so_far_ratio']}x`)"
            if ch.get("is_intraday") and "intraday_volume_so_far_ratio" in ind
            else f"거래량(20일 평균 대비) `{ind['volume_vs_20d_avg']}x`"
        )
        lines.append(
            f"- **보조지표:** RSI(14) `{ind['rsi14']}` | MACD `{ind['macd']}` (Sig `{ind['macd_signal']}`, "
            f"Hist `{ind['macd_hist']}`) | 볼린저 %B `{ind['bb_pct_b']}%` | ATR(14) `{ind['atr14']}` (`{ind['atr_pct']}%`) | "
            f"{vol_line}"
        )
        lines.append(
            f"- **주요 가격대:** 52주 최고 `{lvl['52w_high']}` (고점대비 `{lvl['drawdown_from_52w_high_pct']}%`), "
            f"20일 저항/지지 `{lvl['20d_resistance']}` / `{lvl['20d_support']}`, "
            f"60일 저항/지지 `{lvl['60d_resistance']}` / `{lvl['60d_support']}`"
        )
        if "krx_supply" in ch and "5d_net_buy_krw_million" in ch["krx_supply"]:
            s5 = ch["krx_supply"]["5d_net_buy_krw_million"]
            s20 = ch["krx_supply"]["20d_net_buy_krw_million"]
            lines.append(
                f"- **수급(백만원):** 5일(외인 `{s5['foreign']}`, 기관 `{s5['institution']}`, 개인 `{s5['individual']}`) | "
                f"20일(외인 `{s20['foreign']}`, 기관 `{s20['institution']}`, 개인 `{s20['individual']}`)"
            )
    lines.append("")

    # 2. Macro
    lines.append("## 2. 🌍 매크로 지표 (미국 중심 + 시장 지표 + 한국)")
    macro = bundle.get("macro", {})
    us_fred = macro.get("us_fred", {})
    lines.append(f"### 미국 거시지표 (소스: {us_fred.get('source', 'N/A')})")
    for item in us_fred.get("indicators", []):
        if "error" in item:
            lines.append(f"- {item['label']} (`{item['id']}`): 오류 ({item['error']})")
            continue
        extra = f" | **YoY: `{item['yoy_pct']}%`**" if "yoy_pct" in item else ""
        diff_str = f" (직전대비 `{item['diff']:+}`)" if "diff" in item else ""
        lines.append(f"- **{item['label']}** (`{item['id']}`, {item['date']}): `{item['value']}`{diff_str}{extra}")

    lines.append("")
    lines.append("### 실시간 시장 매크로 지표")
    for px in macro.get("market_proxies", []):
        if "error" in px:
            lines.append(f"- {px['label']} (`{px['symbol']}`): 오류")
            continue
        lines.append(
            f"- **{px['label']}** (`{px['symbol']}`, {px['date']}): `{px['value']}` "
            f"(1D `{px['chg_1d_pct']:+}%`, 5D `{px['chg_5d_pct']}%`)"
        )

    ecos = macro.get("korea_ecos", {})
    lines.append("")
    lines.append("### 한국 거시지표 (ECOS)")
    if ecos.get("status") != "ok":
        lines.append(f"- {ecos.get('note', '미수집')}")
    else:
        for item in ecos.get("indicators", []):
            lines.append(f"- **{item.get('label')}** ({item.get('time')}): `{item.get('value')}`")
    lines.append("")

    # 3. News & Consensus
    lines.append("## 3. 📰 최신 뉴스 & 월가 컨센서스")
    news = bundle.get("news", {})
    for t, info in news.get("tickers", {}).items():
        lines.append(f"### [{t}] 관련 뉴스 & 컨센서스")
        if info.get("analyst_price_targets"):
            lines.append(f"- **월가 목표주가:** `{info['analyst_price_targets']}`")
        if info.get("calendar"):
            lines.append(f"- **주요 일정(실적 등):** `{info['calendar']}`")
        for n in info.get("yfinance_news", [])[:5]:
            lines.append(f"- [YF] {n.get('title')} ({n.get('provider')}, {n.get('published')})")
        for n in info.get("google_news", [])[:5]:
            lines.append(f"- [Google] {n.get('title')} ({n.get('published')})")
        for n in info.get("finnhub_news", [])[:4]:
            lines.append(f"- [Finnhub] {n.get('headline')} ({n.get('source')})")
        if info.get("alphavantage_fundamentals"):
            lines.append(f"- **펀더멘털(Alpha Vantage):** `{info['alphavantage_fundamentals']}`")
        for n in info.get("naver_news", [])[:5]:
            lines.append(f"- [Naver] {n.get('title')} ({n.get('pubDate')})")

    for kw, kw_info in news.get("keywords", {}).items():
        lines.append(f"### 키워드 '{kw}' 뉴스")
        for n in kw_info.get("google_news", [])[:5]:
            lines.append(f"- [Google] {n.get('title')} ({n.get('published')})")
        for n in kw_info.get("naver_news", [])[:5]:
            lines.append(f"- [Naver] {n.get('title')} ({n.get('pubDate')})")

    lines.append("### 🤖 AI 산업 핵심 맥락 (기대 요인 vs 우려 요인)")
    ai_pulse = news.get("ai_pulse", {})
    lines.append("**[기대 / 성장 모멘텀 뉴스]**")
    for n in ai_pulse.get("expectations", [])[:6]:
        lines.append(f"- {n.get('title')} ({n.get('published')})")
    lines.append("**[우려 / 리스크 요인 뉴스]**")
    for n in ai_pulse.get("concerns", [])[:8]:
        lines.append(f"- {n.get('title')} ({n.get('published')})")

    lines.append("### 국내 증권/경제 속보 RSS")
    for feed in news.get("kr_market_rss", []):
        if "error" in feed:
            continue
        lines.append(f"**[{feed['source']}]**")
        for art in feed.get("articles", [])[:3]:
            lines.append(f"- {art.get('title')}")
    lines.append("")

    return "\n".join(lines)


def run_briefing(
    tickers: list[str],
    keywords: list[str],
    holdings: list[str],
    watchlist: list[str],
    portfolio_source: str,
) -> tuple[Path, Path, Path, str]:
    charts = [chart_analyzer.analyze_ticker(t) for t in tickers if t.strip()]
    ticker_names = {
        ch["ticker"]: ch["name"]
        for ch in charts
        if "ticker" in ch and "name" in ch and "error" not in ch
    }
    macro = macro_fetcher.collect_macro_snapshot()
    news = news_fetcher.collect_news_bundle(tickers, keywords, ticker_names=ticker_names)

    now_kst = config.kst_now()
    bundle = {
        "generated_at": now_kst.strftime("%Y-%m-%d %H:%M:%S KST"),
        "portfolio_source": portfolio_source,
        "holdings": holdings,
        "watchlist": watchlist,
        "tickers": tickers,
        "keywords": keywords,
        "charts": charts,
        "macro": macro,
        "news": news,
    }

    stamp = now_kst.strftime("%Y%m%d_%H%M%S")
    json_path = config.OUTPUT_DIR / f"briefing_{stamp}.json"
    md_path = config.OUTPUT_DIR / f"briefing_{stamp}.md"
    latest_md_path = config.OUTPUT_DIR / "latest_briefing.md"

    json_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    md_text = _format_markdown(bundle)
    md_path.write_text(md_text, encoding="utf-8")
    latest_md_path.write_text(md_text, encoding="utf-8")
    return md_path, latest_md_path, json_path, md_text


def main() -> None:
    parser = argparse.ArgumentParser(description="모닝 브리핑 데이터 수집 및 Google Drive 동기화 CLI")
    parser.add_argument(
        "--tickers",
        type=str,
        default="",
        help="쉼표로 구분된 티커 목록 (미지정 시 Google Sheet 또는 portfolio.json 사용)",
    )
    parser.add_argument(
        "--keywords",
        type=str,
        default="",
        help="쉼표로 구분된 뉴스 검색 키워드 (미지정 시 Google Sheet 또는 portfolio.json 사용)",
    )
    parser.add_argument(
        "--skip-sheet",
        action="store_true",
        help="Google Sheet 조회를 건너뛰고 로컬 portfolio.json만 사용",
    )
    parser.add_argument(
        "--upload-drive",
        action="store_true",
        help="생성된 latest_briefing.md를 Google Drive 폴더에 업로드(덮어쓰기)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="터미널에 전체 마크다운 본문 출력 생략",
    )
    args = parser.parse_args()

    def_holdings, def_watchlist, def_keywords, portfolio_source = _resolve_portfolio(
        skip_sheet=args.skip_sheet
    )

    if args.tickers.strip():
        tickers = [chart_analyzer.normalize_ticker(x) for x in args.tickers.split(",") if x.strip()]
        holdings = def_holdings
        watchlist = def_watchlist
        portfolio_source = f"CLI --tickers ({portfolio_source})"
    else:
        tickers = def_holdings + [w for w in def_watchlist if w not in def_holdings]
        holdings = def_holdings
        watchlist = def_watchlist

    keywords = (
        [x.strip() for x in args.keywords.split(",") if x.strip()]
        if args.keywords.strip()
        else def_keywords
    )

    md_path, latest_md_path, json_path, md_text = run_briefing(
        tickers=tickers,
        keywords=keywords,
        holdings=holdings,
        watchlist=watchlist,
        portfolio_source=portfolio_source,
    )

    if not args.quiet:
        print(md_text)
        print("\n" + "=" * 60)
    print(f"Portfolio Source: {portfolio_source}")
    print(f"Saved Markdown:   {md_path}")
    print(f"Saved Latest:     {latest_md_path}")
    print(f"Saved JSON:       {json_path}")

    if args.upload_drive:
        upload_info = google_sync.upload_briefing_to_drive(latest_md_path)
        print(f"Google Drive:     [{upload_info['action']}] {upload_info['name']}")


if __name__ == "__main__":
    main()
