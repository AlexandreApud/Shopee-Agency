"""
Sameday Operational Scorecard Service for Shopee SPX Agências.
Measures the percentage of packages received and dispatched on the same calendar date:
    Sameday (%) = (Packages received and dispatched on same date / Total dispatched packages) * 100

Applies official Shopee SPX scorecard scoring tiers:
- >= 97% : 16 points (Maximum target)
- >= 93% : 12 points (High target)
- >= 90% : 10 points (Minimum acceptable target)
- < 90%  : 0 points (Below minimum target)

Rule:
- Sundays and Brazilian national holidays are excluded from scoring assessment.
"""

from datetime import datetime, date, timedelta
from typing import List, Tuple, Dict, Optional, Any
import pandas as pd

from config import (
    COL_SAMEDAY_STATUS,
    SAMEDAY_STATUS_YES,
    SAMEDAY_STATUS_NO,
    SAMEDAY_STATUS_PENDING,
    SAMEDAY_TIER_GOLD_MIN,
    SAMEDAY_TIER_SILVER_MIN,
    SAMEDAY_TIER_BRONZE_MIN,
    SAMEDAY_POINTS_GOLD,
    SAMEDAY_POINTS_SILVER,
    SAMEDAY_POINTS_BRONZE,
    SAMEDAY_POINTS_NONE,
)
from models import DailySamedayMetric, MonthlySamedaySummary

WEEKDAYS_PT = [
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
]


class SamedayCalculator:
    """
    Calculates same-day fulfillment operational performance and Shopee SPX scorecard points.
    """

    @staticmethod
    def calculate_easter(year: int) -> date:
        """Computes Easter Sunday date for any given Gregorian calendar year."""
        a = year % 19
        b = year // 100
        c = year % 100
        d = b // 4
        e = b % 4
        f = (b + 8) // 25
        g = (b - f + 1) // 3
        h = (19 * a + b - d - g + 15) % 30
        i = c // 4
        k = c % 4
        l = (32 + 2 * e + 2 * i - h - k) % 7
        m = (a + 11 * h + 22 * l) // 451
        month = (h + l - 7 * m + 114) // 31
        day = ((h + l - 7 * m + 114) % 31) + 1
        return date(year, month, day)

    @classmethod
    def get_national_holidays(cls, year: int) -> Dict[date, str]:
        """Returns map of Brazilian national holidays for the specified year."""
        holidays: Dict[date, str] = {
            date(year, 1, 1): "Confraternização Universal",
            date(year, 4, 21): "Tiradentes",
            date(year, 5, 1): "Dia do Trabalhador",
            date(year, 9, 7): "Independência do Brasil",
            date(year, 10, 12): "Nossa Senhora Aparecida",
            date(year, 11, 2): "Finados",
            date(year, 11, 15): "Proclamação da República",
            date(year, 11, 20): "Dia da Consciência Negra",
            date(year, 12, 25): "Natal",
        }
        easter = cls.calculate_easter(year)
        holidays[easter - timedelta(days=47)] = "Carnaval"
        holidays[easter - timedelta(days=2)] = "Sexta-feira Santa"
        holidays[easter + timedelta(days=60)] = "Corpus Christi"
        return holidays

    @classmethod
    def is_eligible_date(cls, target_date: date) -> Tuple[bool, str]:
        """
        Determines if a date is eligible for Sameday scoring.
        Sundays and national holidays do not count towards the official Shopee scorecard.
        """
        if target_date.weekday() == 6:
            return False, "Domingo"

        holidays = cls.get_national_holidays(target_date.year)
        if target_date in holidays:
            return False, f"Feriado Nacional ({holidays[target_date]})"

        return True, ""

    @staticmethod
    def is_sameday(inbound_dt: Any, outbound_dt: Any) -> bool:
        """
        Returns True if package inbound and outbound occurred on the exact same calendar date.
        Time of the day does not affect the calculation.
        """
        if pd.isna(inbound_dt) or pd.isna(outbound_dt):
            return False
        try:
            t_in = pd.to_datetime(inbound_dt)
            t_out = pd.to_datetime(outbound_dt)
            return t_in.date() == t_out.date()
        except Exception:
            return False

    @staticmethod
    def calculate_points(sameday_percentage: float) -> int:
        """
        Computes Shopee SPX scorecard points based on Sameday rate:
        - >= 97% : 16 points
        - >= 93% : 12 points
        - >= 90% : 10 points
        - < 90%  : 0 points
        """
        if sameday_percentage >= SAMEDAY_TIER_GOLD_MIN:
            return SAMEDAY_POINTS_GOLD
        if sameday_percentage >= SAMEDAY_TIER_SILVER_MIN:
            return SAMEDAY_POINTS_SILVER
        if sameday_percentage >= SAMEDAY_TIER_BRONZE_MIN:
            return SAMEDAY_POINTS_BRONZE
        return SAMEDAY_POINTS_NONE

    @staticmethod
    def get_tier_label(sameday_percentage: float) -> str:
        """Returns human-readable Portuguese tier description."""
        if sameday_percentage >= SAMEDAY_TIER_GOLD_MIN:
            return "≥ 97% (16 pontos - Excelente)"
        if sameday_percentage >= SAMEDAY_TIER_SILVER_MIN:
            return "≥ 93% (12 pontos - Bom)"
        if sameday_percentage >= SAMEDAY_TIER_BRONZE_MIN:
            return "≥ 90% (10 pontos - Meta Mínima)"
        return "< 90% (0 pontos - Abaixo da Meta)"

    @classmethod
    def calculate_daily_metrics(
        cls,
        df_dropoff: pd.DataFrame,
        inbound_col: str = "inbound_time",
        outbound_col: str = "outbound_time",
    ) -> List[DailySamedayMetric]:
        """
        Processes dropoff orders and generates day-by-day Sameday metrics based on outbound date.

        :param df_dropoff: DataFrame containing dropoff orders.
        :param inbound_col: Column name with entry timestamps.
        :param outbound_col: Column name with dispatch timestamps.
        :return: Chronologically sorted list of DailySamedayMetric.
        """
        if df_dropoff.empty:
            return []

        # Identify actual column names if not exact
        cols = list(df_dropoff.columns)
        actual_in = inbound_col if inbound_col in cols else next((c for c in cols if "inbound" in c.lower() or "recebimento" in c.lower()), cols[8] if len(cols) > 8 else None)
        actual_out = outbound_col if outbound_col in cols else next((c for c in cols if "outbound" in c.lower() or "saída" in c.lower() or "envio" in c.lower()), cols[9] if len(cols) > 9 else None)

        if not actual_in or not actual_out:
            return []

        # Defensively exclude any collection / buyer pick-up orders if present in the DataFrame
        for type_col in ["order_type", "Tag", "Tipo", "tipo"]:
            if type_col in df_dropoff.columns:
                df_dropoff = df_dropoff[
                    ~df_dropoff[type_col].astype(str).str.lower().str.contains("collection|retirada", na=False)
                ]

        # Filter strictly dispatched packages with valid outbound timestamp
        mask_dispatched = (
            df_dropoff[actual_out].notna()
            & (df_dropoff[actual_out].astype(str).str.strip() != "")
            & (df_dropoff[actual_out].astype(str) != "nan")
        )
        df_valid = df_dropoff[mask_dispatched].copy()
        if df_valid.empty:
            return []

        df_valid["_in_dt"] = pd.to_datetime(df_valid[actual_in], errors="coerce")
        df_valid["_out_dt"] = pd.to_datetime(df_valid[actual_out], errors="coerce")
        df_valid = df_valid[df_valid["_in_dt"].notna() & df_valid["_out_dt"].notna()]
        if df_valid.empty:
            return []

        df_valid["_in_date"] = df_valid["_in_dt"].dt.date
        df_valid["_out_date"] = df_valid["_out_dt"].dt.date
        df_valid["_is_sameday"] = df_valid["_in_date"] == df_valid["_out_date"]

        daily_metrics: List[DailySamedayMetric] = []
        grouped = df_valid.groupby("_out_date", sort=True)

        for out_date, group in grouped:
            total = len(group)
            sameday = int(group["_is_sameday"].sum())
            prior = total - sameday
            rate = round((sameday / total) * 100.0, 1) if total > 0 else 0.0

            is_elig, reason = cls.is_eligible_date(out_date)
            points = cls.calculate_points(rate) if is_elig else 0
            tier_str = cls.get_tier_label(rate) if is_elig else f"Não Apurado ({reason})"

            weekday_name = WEEKDAYS_PT[out_date.weekday()]
            metric = DailySamedayMetric(
                dispatch_date=out_date,
                date_formatted=out_date.strftime("%d/%m/%Y"),
                weekday_name=weekday_name,
                total_dispatched=total,
                sameday_count=sameday,
                prior_days_count=prior,
                sameday_percentage=rate,
                points=points,
                tier_label=tier_str,
                is_eligible=is_elig,
                status_note=reason,
            )
            daily_metrics.append(metric)

        return daily_metrics

    @classmethod
    def calculate_monthly_summary(
        cls, daily_metrics: List[DailySamedayMetric]
    ) -> MonthlySamedaySummary:
        """
        Consolidates daily metrics into an overall monthly Sameday summary and total score.

        :param daily_metrics: List of daily metrics for the month.
        :return: MonthlySamedaySummary object.
        """
        if not daily_metrics:
            return MonthlySamedaySummary(
                total_dispatched=0,
                total_sameday=0,
                overall_percentage=0.0,
                overall_points=0,
                tier_label="Sem dados de expedição",
                eligible_days_count=0,
                target_met_days_count=0,
                daily_metrics=[],
            )

        # Aggregate across eligible operating days
        eligible_days = [d for d in daily_metrics if d.is_eligible and d.total_dispatched > 0]
        if not eligible_days:
            # Fallback to all days if all fall on non-standard days
            eligible_days = [d for d in daily_metrics if d.total_dispatched > 0]

        total_disp = sum(d.total_dispatched for d in eligible_days)
        total_same = sum(d.sameday_count for d in eligible_days)
        overall_pct = round((total_same / total_disp) * 100.0, 1) if total_disp > 0 else 0.0
        overall_pts = cls.calculate_points(overall_pct)
        tier_str = cls.get_tier_label(overall_pct)

        met_target = sum(1 for d in eligible_days if d.sameday_percentage >= SAMEDAY_TIER_BRONZE_MIN)

        return MonthlySamedaySummary(
            total_dispatched=total_disp,
            total_sameday=total_same,
            overall_percentage=overall_pct,
            overall_points=overall_pts,
            tier_label=tier_str,
            eligible_days_count=len(eligible_days),
            target_met_days_count=met_target,
            daily_metrics=daily_metrics,
        )

    @classmethod
    def enrich_dataframe_with_sameday(
        cls,
        df: pd.DataFrame,
        inbound_col: str,
        outbound_col: str,
    ) -> pd.DataFrame:
        """
        Appends the COL_SAMEDAY_STATUS column ('Sim', 'Não', 'Pendente') to the DataFrame.
        """
        enriched = df.copy()
        sameday_statuses = []

        in_series = pd.to_datetime(enriched[inbound_col], errors="coerce")
        out_series = pd.to_datetime(enriched[outbound_col], errors="coerce")

        for t_in, t_out in zip(in_series, out_series):
            if pd.isna(t_out):
                sameday_statuses.append(SAMEDAY_STATUS_PENDING)
            elif pd.isna(t_in):
                sameday_statuses.append(SAMEDAY_STATUS_NO)
            elif t_in.date() == t_out.date():
                sameday_statuses.append(SAMEDAY_STATUS_YES)
            else:
                sameday_statuses.append(SAMEDAY_STATUS_NO)

        enriched[COL_SAMEDAY_STATUS] = sameday_statuses
        return enriched
