"""Daily chart data fetcher and technical indicator analyzer."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

import FinanceDataReader as fdr
import numpy as np
import pandas as pd
import yfinance as yf
from ta.momentum import RSIIndicator
from ta.trend import MACD
from ta.volatility import AverageTrueRange, BollingerBands

import config


def normalize_ticker(ticker: str) -> str:
    """Normalize ticker string; pad numeric KRX codes to 6 digits (e.g., 5930 -> 005930)."""
    clean = ticker.strip().upper()
    if re.fullmatch(r"\d{1,6}", clean):
        return clean.zfill(6)
    return clean


def is_kr_ticker(ticker: str) -> bool:
    """Return True if the ticker is a 6-digit KRX stock code."""
    return bool(re.fullmatch(r"\d{6}", normalize_ticker(ticker)))


def _fetch_kr_ohlcv(code: str, days: int = 420) -> tuple[pd.DataFrame, str, dict[str, Any]]:
    now_kst = config.kst_now()
    start = (now_kst - timedelta(days=days)).strftime("%Y-%m-%d")
    df = fdr.DataReader(code, start)
    name = code
    supply_data: dict[str, Any] = {}

    try:
        from pykrx import stock

        name = stock.get_market_ticker_name(code) or code
        end_str = now_kst.strftime("%Y%m%d")
        start_str = (now_kst - timedelta(days=35)).strftime("%Y%m%d")
        inv_df = stock.get_market_trading_value_by_date(start_str, end_str, code)
        if inv_df is not None and not inv_df.empty:
            recent_5 = inv_df.tail(5).sum()
            recent_20 = inv_df.tail(20).sum()
            supply_data = {
                "5d_net_buy_krw_million": {
                    "institution": round(float(recent_5.get("기관합계", 0)) / 1e6, 1),
                    "foreign": round(float(recent_5.get("외국인합계", 0)) / 1e6, 1),
                    "individual": round(float(recent_5.get("개인", 0)) / 1e6, 1),
                },
                "20d_net_buy_krw_million": {
                    "institution": round(float(recent_20.get("기관합계", 0)) / 1e6, 1),
                    "foreign": round(float(recent_20.get("외국인합계", 0)) / 1e6, 1),
                    "individual": round(float(recent_20.get("개인", 0)) / 1e6, 1),
                },
            }
    except Exception as exc:
        supply_data = {"error": f"pykrx 수급 조회 생략: {exc}"}

    return df, name, supply_data


def _normalize_ohlcv_df(df: pd.DataFrame | None) -> pd.DataFrame:
    """Flatten MultiIndex columns, drop NaN Close rows, and normalize DatetimeIndex to tz-naive."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [str(c[0]).capitalize() for c in out.columns]
    else:
        out.columns = [str(c).capitalize() for c in out.columns]
    if "Close" not in out.columns:
        return pd.DataFrame()
    out["Close"] = pd.to_numeric(out["Close"], errors="coerce")
    out = out.dropna(subset=["Close"])
    if out.empty:
        return out
    idx = pd.to_datetime(out.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    out.index = idx.normalize()
    return out[~out.index.duplicated(keep="last")].sort_index()


def _merge_newer_bars(base_df: pd.DataFrame, cand_df: pd.DataFrame) -> pd.DataFrame:
    if cand_df.empty:
        return base_df
    if base_df.empty:
        return cand_df
    if cand_df.index[-1] > base_df.index[-1]:
        combined = pd.concat([base_df, cand_df])
        return combined[~combined.index.duplicated(keep="last")].sort_index()
    return base_df


def _fetch_yf_ohlcv(ticker: str) -> tuple[pd.DataFrame, str, dict[str, Any]]:
    t = yf.Ticker(ticker)
    df = _normalize_ohlcv_df(t.history(period="2y", interval="1d", auto_adjust=True))
    try:
        recent_yf = _normalize_ohlcv_df(
            yf.download(ticker, period="1mo", interval="1d", auto_adjust=True, progress=False)
        )
        df = _merge_newer_bars(df, recent_yf)
    except Exception:
        pass
    try:
        start_1m = (config.kst_now() - timedelta(days=35)).strftime("%Y-%m-%d")
        recent_fdr = _normalize_ohlcv_df(fdr.DataReader(ticker, start_1m))
        df = _merge_newer_bars(df, recent_fdr)
    except Exception:
        pass

    name = ticker
    try:
        info = t.fast_info
        if hasattr(info, "currency"):
            name = f"{ticker} ({info.currency})"
    except Exception:
        pass
    return df, name, {}


def _classify_ma_alignment(
    price: float, sma5: float, sma20: float, sma60: float, sma120: float, sma200: float
) -> str:
    vals = [v for v in [sma5, sma20, sma60, sma120, sma200] if not np.isnan(v)]
    if len(vals) >= 4 and sma5 > sma20 > sma60 > sma120:
        return "정배열 (단기>중기>장기 강세)"
    if len(vals) >= 4 and sma5 < sma20 < sma60 < sma120:
        return "역배열 (단기<중기<장기 약세)"
    if price > sma20 and price > sma60:
        return "중단기 회복/상승 혼조"
    if price < sma20 and price < sma60:
        return "중단기 조정/약세 혼조"
    return "방향성 탐색 혼조"


def analyze_ticker(ticker: str) -> dict[str, Any]:
    """Fetch daily OHLCV and compute trend, momentum, volatility, and key levels."""
    clean_ticker = normalize_ticker(ticker)
    try:
        if is_kr_ticker(clean_ticker):
            df, name, supply = _fetch_kr_ohlcv(clean_ticker)
            market = "KRX"
        else:
            df, name, supply = _fetch_yf_ohlcv(clean_ticker)
            market = "GLOBAL"

        if df is None or df.empty:
            return {"ticker": clean_ticker, "error": "일봉 데이터가 부족하거나 조회할 수 없습니다."}

        df = df.rename(columns={c: c.capitalize() for c in df.columns})
        df["Close"] = pd.to_numeric(df["Close"], errors="coerce")
        df = df.dropna(subset=["Close"])
        if len(df) < 30:
            return {"ticker": clean_ticker, "error": "일봉 데이터가 부족하거나 조회할 수 없습니다."}

        close = df["Close"].astype(float)
        high = pd.to_numeric(df["High"], errors="coerce").fillna(close).astype(float)
        low = pd.to_numeric(df["Low"], errors="coerce").fillna(close).astype(float)
        volume = pd.to_numeric(df["Volume"], errors="coerce").fillna(0.0).astype(float)

        latest_close = float(close.iloc[-1])
        prev_close = float(close.iloc[-2])
        chg_1d = ((latest_close / prev_close) - 1) * 100
        chg_5d = ((latest_close / float(close.iloc[-6])) - 1) * 100 if len(close) >= 6 else np.nan
        chg_20d = ((latest_close / float(close.iloc[-21])) - 1) * 100 if len(close) >= 21 else np.nan
        chg_60d = ((latest_close / float(close.iloc[-61])) - 1) * 100 if len(close) >= 61 else np.nan

        sma5 = float(close.rolling(5).mean().iloc[-1])
        sma20 = float(close.rolling(20).mean().iloc[-1])
        sma60 = float(close.rolling(60).mean().iloc[-1])
        sma120 = float(close.rolling(120).mean().iloc[-1]) if len(close) >= 120 else np.nan
        sma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else np.nan

        rsi14 = float(RSIIndicator(close=close, window=14).rsi().iloc[-1])
        macd_ind = MACD(close=close)
        macd_val = float(macd_ind.macd().iloc[-1])
        macd_sig = float(macd_ind.macd_signal().iloc[-1])
        macd_hist = float(macd_ind.macd_diff().iloc[-1])

        bb = BollingerBands(close=close, window=20, window_dev=2)
        bb_upper = float(bb.bollinger_hband().iloc[-1])
        bb_lower = float(bb.bollinger_lband().iloc[-1])
        bb_pband = float(bb.bollinger_pband().iloc[-1]) * 100

        atr14 = float(AverageTrueRange(high=high, low=low, close=close, window=14).average_true_range().iloc[-1])
        atr_pct = (atr14 / latest_close) * 100 if latest_close else np.nan

        last_date = str(df.index[-1])[:10]
        now_kst = config.kst_now()
        is_krx_intraday = (
            market == "KRX"
            and last_date == now_kst.strftime("%Y-%m-%d")
            and (9, 0) <= (now_kst.hour, now_kst.minute) < (15, 35)
        )

        vol_latest = float(volume.iloc[-1])
        vol_avg20 = float(volume.rolling(20).mean().iloc[-1])
        intraday_vol_ratio = (vol_latest / vol_avg20) if vol_avg20 > 0 else np.nan
        if is_krx_intraday and len(volume) >= 22:
            prev_vol = float(volume.iloc[-2])
            prev_avg20 = float(volume.iloc[:-1].rolling(20).mean().iloc[-1])
            vol_ratio = (prev_vol / prev_avg20) if prev_avg20 > 0 else intraday_vol_ratio
        else:
            vol_ratio = intraday_vol_ratio

        window_252 = min(len(close), 252)
        high_52w = float(high.tail(window_252).max())
        low_52w = float(low.tail(window_252).min())
        drawdown_52w = ((latest_close / high_52w) - 1) * 100

        res_20d = float(high.tail(20).max())
        sup_20d = float(low.tail(20).min())
        res_60d = float(high.tail(60).max())
        sup_60d = float(low.tail(60).min())

        def _fmt(val: float, digits: int = 2) -> float | None:
            return None if np.isnan(val) else round(val, digits)

        result: dict[str, Any] = {
            "ticker": clean_ticker,
            "name": name,
            "market": market,
            "last_date": last_date,
            "is_intraday": is_krx_intraday,
            "close": round(latest_close, 2),
            "returns_pct": {
                "1d": _fmt(chg_1d),
                "5d": _fmt(chg_5d),
                "20d": _fmt(chg_20d),
                "60d": _fmt(chg_60d),
            },
            "moving_averages": {
                "sma5": _fmt(sma5),
                "sma20": _fmt(sma20),
                "sma60": _fmt(sma60),
                "sma120": _fmt(sma120),
                "sma200": _fmt(sma200),
                "disparity_20d_pct": _fmt(((latest_close / sma20) - 1) * 100),
                "disparity_60d_pct": _fmt(((latest_close / sma60) - 1) * 100),
                "alignment": _classify_ma_alignment(latest_close, sma5, sma20, sma60, sma120, sma200),
            },
            "indicators": {
                "rsi14": _fmt(rsi14),
                "macd": _fmt(macd_val, 3),
                "macd_signal": _fmt(macd_sig, 3),
                "macd_hist": _fmt(macd_hist, 3),
                "bb_upper": _fmt(bb_upper),
                "bb_lower": _fmt(bb_lower),
                "bb_pct_b": _fmt(bb_pband, 1),
                "atr14": _fmt(atr14),
                "atr_pct": _fmt(atr_pct),
                "volume_vs_20d_avg": _fmt(vol_ratio),
                **(
                    {"intraday_volume_so_far_ratio": _fmt(intraday_vol_ratio)}
                    if is_krx_intraday
                    else {}
                ),
            },
            "levels": {
                "52w_high": round(high_52w, 2),
                "52w_low": round(low_52w, 2),
                "drawdown_from_52w_high_pct": round(drawdown_52w, 2),
                "20d_resistance": round(res_20d, 2),
                "20d_support": round(sup_20d, 2),
                "60d_resistance": round(res_60d, 2),
                "60d_support": round(sup_60d, 2),
            },
        }
        if supply:
            result["krx_supply"] = supply
        return result
    except Exception as exc:
        return {"ticker": clean_ticker, "error": str(exc)}
