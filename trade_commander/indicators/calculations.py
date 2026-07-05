"""Deterministic technical indicator calculations.

The functions in this module operate only on the input series passed to them.
They do not fetch data, mutate storage, generate signals, or make trade
decisions.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(values: pd.Series, window: int) -> pd.Series:
    """Simple moving average."""

    _validate_positive_window(window)
    return _numeric_series(values).rolling(window=window, min_periods=window).mean()


def ema(values: pd.Series, window: int) -> pd.Series:
    """Exponential moving average using pandas' non-adjusted recursive formula."""

    _validate_positive_window(window)
    return _numeric_series(values).ewm(span=window, adjust=False, min_periods=window).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative strength index using Wilder-style exponential smoothing."""

    _validate_positive_window(period)
    close_values = _numeric_series(close)
    delta = close_values.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    average_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    average_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()

    rs = _safe_divide(average_gain, average_loss)
    result = 100 - (100 / (1 + rs))
    result = result.mask((average_loss == 0) & (average_gain > 0), 100.0)
    result = result.mask((average_loss == 0) & (average_gain == 0), 50.0)
    return result


def macd(
    close: pd.Series,
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> pd.DataFrame:
    """Moving average convergence divergence."""

    _validate_positive_window(fast_period)
    _validate_positive_window(slow_period)
    _validate_positive_window(signal_period)
    if fast_period >= slow_period:
        raise ValueError("fast_period must be less than slow_period")

    close_values = _numeric_series(close)
    macd_line = ema(close_values, fast_period) - ema(close_values, slow_period)
    signal_line = macd_line.ewm(
        span=signal_period,
        adjust=False,
        min_periods=signal_period,
    ).mean()

    return pd.DataFrame(
        {
            "macd_line": macd_line,
            "signal_line": signal_line,
            "histogram": macd_line - signal_line,
        },
        index=close.index,
    )


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """True range used by ATR and ADX."""

    high_values = _numeric_series(high)
    low_values = _numeric_series(low)
    close_values = _numeric_series(close)
    previous_close = close_values.shift(1)

    ranges = pd.concat(
        [
            high_values - low_values,
            (high_values - previous_close).abs(),
            (low_values - previous_close).abs(),
        ],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average true range using Wilder-style exponential smoothing."""

    _validate_positive_window(period)
    ranges = true_range(high, low, close)
    return ranges.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.DataFrame:
    """Average directional index.

    This is a clear Wilder-style implementation using pandas `ewm` smoothing.
    TA-Lib and some charting packages differ slightly in how the first smoothed
    value is seeded, so tiny early-period differences are expected.
    """

    _validate_positive_window(period)
    high_values = _numeric_series(high)
    low_values = _numeric_series(low)

    up_move = high_values.diff()
    down_move = low_values.shift(1) - low_values

    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=high_values.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=high_values.index,
    )

    smoothed_plus_dm = plus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    smoothed_minus_dm = minus_dm.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    average_true_range = atr(high, low, close, period=period)

    plus_di = 100 * _safe_divide(smoothed_plus_dm, average_true_range)
    minus_di = 100 * _safe_divide(smoothed_minus_dm, average_true_range)
    dx = 100 * _safe_divide((plus_di - minus_di).abs(), plus_di + minus_di)
    adx_line = dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()

    return pd.DataFrame(
        {
            "adx_14": adx_line.clip(lower=0, upper=100),
            "plus_di_14": plus_di.clip(lower=0, upper=100),
            "minus_di_14": minus_di.clip(lower=0, upper=100),
        },
        index=high.index,
    ).rename(
        columns={
            "adx_14": f"adx_{period}",
            "plus_di_14": f"plus_di_{period}",
            "minus_di_14": f"minus_di_{period}",
        },
    )


def bollinger_bands(
    close: pd.Series,
    window: int = 20,
    num_std: float = 2.0,
) -> pd.DataFrame:
    """Bollinger Bands using rolling population standard deviation."""

    _validate_positive_window(window)
    close_values = _numeric_series(close)
    middle = sma(close_values, window)
    rolling_std = close_values.rolling(window=window, min_periods=window).std(ddof=0)
    upper = middle + (num_std * rolling_std)
    lower = middle - (num_std * rolling_std)
    bandwidth = _safe_divide(upper - lower, middle)

    suffix = f"_{window}"
    return pd.DataFrame(
        {
            f"bb_middle{suffix}": middle,
            f"bb_upper{suffix}": upper,
            f"bb_lower{suffix}": lower,
            f"bb_bandwidth{suffix}": bandwidth,
        },
        index=close.index,
    )


def rolling_high(high: pd.Series, window: int) -> pd.Series:
    """Rolling high over a fixed lookback window."""

    _validate_positive_window(window)
    return _numeric_series(high).rolling(window=window, min_periods=window).max()


def rolling_low(low: pd.Series, window: int) -> pd.Series:
    """Rolling low over a fixed lookback window."""

    _validate_positive_window(window)
    return _numeric_series(low).rolling(window=window, min_periods=window).min()


def volume_ratio(volume: pd.Series, window: int = 20) -> pd.Series:
    """Current volume divided by rolling average volume."""

    _validate_positive_window(window)
    volume_values = _numeric_series(volume)
    average_volume = volume_values.rolling(window=window, min_periods=window).mean()
    return _safe_divide(volume_values, average_volume)


def returns(close: pd.Series, periods: tuple[int, ...] = (1, 5, 20)) -> pd.DataFrame:
    """Percentage returns over one or more lookback periods."""

    close_values = _numeric_series(close)
    data: dict[str, pd.Series] = {}
    for period in periods:
        _validate_positive_window(period)
        data[f"return_{period}d"] = (close_values / close_values.shift(period)) - 1

    return pd.DataFrame(data, index=close.index)


def _numeric_series(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype("float64")


def _safe_divide(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    return numerator / denominator.replace(0, np.nan)


def _validate_positive_window(window: int) -> None:
    if window < 1:
        raise ValueError("window must be greater than 0")
