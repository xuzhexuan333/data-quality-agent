"""Pandas-based profiling for finance warehouse tables."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from app.financial_data import FinanceRepository
from app.models import FinancialColumnProfile, FinancialTableProfile


class FinancialProfiler:
    name = "financial_pandas_profiler"

    def __init__(self, repository: FinanceRepository) -> None:
        self.repository = repository

    def profile(self, table_name: str) -> FinancialTableProfile:
        meta = self.repository.table_meta(table_name)
        frame = self.repository.load_table(table_name)
        columns = [self._profile_column(column, frame[column], column in meta.numeric_columns) for column in frame.columns]
        return FinancialTableProfile(
            table_name=table_name,
            layer=meta.layer,
            row_count=len(frame),
            column_count=len(frame.columns),
            generated_at=datetime.now(timezone.utc),
            columns=columns,
        )

    def _profile_column(
        self,
        column: str,
        series: pd.Series,
        numeric_hint: bool,
    ) -> FinancialColumnProfile:
        non_null = series.dropna()
        missing_count = int(series.isna().sum())
        missing_rate = round(float(series.isna().mean()) if len(series) else 0.0, 4)
        samples = [str(value) for value in non_null.head(3).tolist()]
        top_values = [
            {"value": str(value), "count": int(count)}
            for value, count in non_null.value_counts().head(5).items()
        ]

        numeric_count: int | None = None
        numeric_invalid_count: int | None = None
        min_value = max_value = mean_value = median_value = None
        is_numeric = numeric_hint or pd.api.types.is_numeric_dtype(series)
        if is_numeric:
            numeric = pd.to_numeric(series, errors="coerce")
            numeric_count = int(numeric.notna().sum())
            numeric_invalid_count = int(len(non_null) - numeric_count)
            if numeric_count:
                min_value = round(float(numeric.min()), 4)
                max_value = round(float(numeric.max()), 4)
                mean_value = round(float(numeric.mean()), 4)
                median_value = round(float(numeric.median()), 4)

        return FinancialColumnProfile(
            column=column,
            dtype=str(series.dtype),
            missing_count=missing_count,
            missing_rate=missing_rate,
            unique_count=int(series.nunique(dropna=True)),
            sample_values=samples,
            top_values=top_values,
            numeric_count=numeric_count,
            numeric_invalid_count=numeric_invalid_count,
            min_value=min_value,
            max_value=max_value,
            mean_value=mean_value,
            median_value=median_value,
        )
