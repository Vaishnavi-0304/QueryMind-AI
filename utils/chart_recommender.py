"""Smart chart recommendation engine based on actual DataFrame column types and cardinality."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd


def _is_date_like_series(col_name: str, series: pd.Series) -> bool:
    if pd.api.types.is_datetime64_any_dtype(series):
        return True
    name_l = col_name.lower()
    if any(tok in name_l for tok in ("date", "month", "year", "quarter", "week", "day", "time", "created", "updated")):
        sample = series.dropna().astype(str).head(25)
        if not sample.empty:
            try:
                parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
                return float(parsed.notna().mean()) >= 0.7
            except Exception:
                return False
    return False


def _is_id_like_column(col_name: str) -> bool:
    name_l = col_name.lower()
    return name_l == "id" or name_l.endswith("_id") or name_l.endswith("_uuid")


def recommend_charts(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """
    Analyze actual DataFrame columns and data types and return ordered, meaningful
    chart recommendations (never recommending nonsensical charts for tiny/flat data).
    Each entry contains: chart_type, x_col, y_col, reason.
    """
    if df is None or df.empty or len(df.columns) == 0:
        return []

    n_rows = len(df)
    all_cols = [str(c) for c in df.columns]
    numeric_cols = [
        str(c)
        for c in df.select_dtypes(include="number").columns.tolist()
        if not _is_id_like_column(str(c))
    ]
    date_cols = [c for c in all_cols if _is_date_like_series(c, df[c])]
    cat_cols = [
        c
        for c in all_cols
        if c not in numeric_cols
        and c not in date_cols
        and not _is_id_like_column(c)
        and 1 <= int(df[c].nunique(dropna=True)) <= 50
    ]

    recs: List[Dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(chart_type: str, x_col: str, y_col: str | None, reason: str) -> None:
        key = (chart_type, x_col, y_col or "")
        if key not in seen:
            seen.add(key)
            recs.append(
                {
                    "chart_type": chart_type,
                    "x_col": x_col,
                    "y_col": y_col,
                    "reason": reason,
                }
            )

    # Single-row KPI result — charts are usually meaningless
    if n_rows < 2:
        return []

    # 1. Time trend (Line) when date + numeric columns exist
    if date_cols and numeric_cols:
        _add(
            "Line",
            date_cols[0],
            numeric_cols[0],
            f"Shows how `{numeric_cols[0]}` changes over `{date_cols[0]}`.",
        )

    # 2. Category comparison (Bar) when categorical + numeric exist
    if cat_cols and numeric_cols:
        _add(
            "Bar",
            cat_cols[0],
            numeric_cols[0],
            f"Compares `{numeric_cols[0]}` across `{cat_cols[0]}` categories.",
        )
        uniq = int(df[cat_cols[0]].nunique(dropna=True))
        if 2 <= uniq <= 7:
            _add(
                "Pie",
                cat_cols[0],
                numeric_cols[0],
                f"Highlights proportional share across {uniq} `{cat_cols[0]}` groups.",
            )

    # 3. Correlation (Scatter) when 2+ numeric metrics exist
    if len(numeric_cols) >= 2:
        _add(
            "Scatter",
            numeric_cols[0],
            numeric_cols[1],
            f"Explores the relationship between `{numeric_cols[0]}` and `{numeric_cols[1]}`.",
        )

    # 4. Distribution (Histogram) when a numeric column exists
    if numeric_cols:
        _add(
            "Histogram",
            numeric_cols[0],
            numeric_cols[0],
            f"Shows the value distribution of `{numeric_cols[0]}`.",
        )

    # 5. Category frequency (Bar Count) when only categorical data exists
    if not recs and cat_cols:
        _add(
            "Bar",
            cat_cols[0],
            None,
            f"Counts record frequency for each `{cat_cols[0]}` value.",
        )

    return recs[:4]
