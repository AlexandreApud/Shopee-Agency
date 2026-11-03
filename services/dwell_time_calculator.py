"""
Dwell Time (Tempo de Permanência) Calculator module for Shopee Agency Pro.
Computes physical time elapsed from parcel arrival (inbound) until departure (outbound),
categorizing packages into operational dwell tiers for both Drop-off and Collection orders.
"""

from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
import pandas as pd

from models import DwellTimeMetric, DwellTimeSummary

DWELL_TIER_UNDER_4H = "Até 4 horas"
DWELL_TIER_4_TO_12H = "4h a 12 horas"
DWELL_TIER_12_TO_24H = "12h a 24 horas"
DWELL_TIER_1_TO_3D = "1 a 3 dias"
DWELL_TIER_3_TO_7D = "3 a 7 dias"
DWELL_TIER_OVER_7D = "Mais de 7 dias (Crítico)"

ALL_DWELL_TIERS = [
    DWELL_TIER_UNDER_4H,
    DWELL_TIER_4_TO_12H,
    DWELL_TIER_12_TO_24H,
    DWELL_TIER_1_TO_3D,
    DWELL_TIER_3_TO_7D,
    DWELL_TIER_OVER_7D,
]


class DwellTimeCalculator:
    """
    Calculates physical dwell duration of packages in the agency.
    """

    @staticmethod
    def format_dwell_seconds(seconds: int) -> str:
        """
        Formats total seconds into human-readable Portuguese duration.
        Examples: '45 min', '04h 20m', '2d 06h 15m'.
        """
        if seconds < 0:
            return "00:00:00"

        td = timedelta(seconds=seconds)
        total_seconds = int(td.total_seconds())
        days = total_seconds // 86400
        rem = total_seconds % 86400
        hours = rem // 3600
        minutes = (rem % 3600) // 60

        if days > 0:
            return f"{days}d {hours:02d}h {minutes:02d}m"
        elif hours > 0:
            return f"{hours:02d}h {minutes:02d}m"
        else:
            return f"{minutes:02d} min"

    @classmethod
    def get_tier_label(cls, hours: float) -> str:
        """Categorizes package dwell duration in hours into an operational tier."""
        if hours <= 4.0:
            return DWELL_TIER_UNDER_4H
        elif hours <= 12.0:
            return DWELL_TIER_4_TO_12H
        elif hours <= 24.0:
            return DWELL_TIER_12_TO_24H
        elif hours <= 72.0:
            return DWELL_TIER_1_TO_3D
        elif hours <= 168.0:
            return DWELL_TIER_3_TO_7D
        else:
            return DWELL_TIER_OVER_7D

    @classmethod
    def calculate_summary(
        cls,
        df_dropoff: Optional[pd.DataFrame] = None,
        df_collection: Optional[pd.DataFrame] = None,
        reference_month: Optional[str] = None,
    ) -> DwellTimeSummary:
        """
        Calculates consolidated dwell time metrics across Drop-off and Collection orders.

        :param df_dropoff: DataFrame of Drop-off orders from SQLite repository.
        :param df_collection: DataFrame of Collection orders from SQLite repository.
        :param reference_month: Optional 'YYYY-MM' month tag.
        :return: DwellTimeSummary object with averages, distribution, and top longest packages.
        """
        metrics: List[DwellTimeMetric] = []
        dropoff_dwell_seconds: List[int] = []
        collection_dwell_seconds: List[int] = []

        now = datetime.now()

        # 1. Process Drop-off orders
        if df_dropoff is not None and not df_dropoff.empty:
            for _, r in df_dropoff.iterrows():
                code = str(r.get("tracking_code") or r.get("Tracking Number") or "").strip()
                if not code or code == "nan":
                    continue

                in_raw = r.get("inbound_time") or r.get("DOP Received Time")
                out_raw = r.get("outbound_time") or r.get("DOP Outbound Time")

                try:
                    t_in = pd.to_datetime(in_raw) if pd.notna(in_raw) and str(in_raw).strip() != "" else None
                except Exception:
                    t_in = None

                if t_in is None:
                    continue

                try:
                    t_out = pd.to_datetime(out_raw) if pd.notna(out_raw) and str(out_raw).strip() != "" else None
                except Exception:
                    t_out = None

                is_pending = (t_out is None)
                end_time = t_out if t_out is not None else now
                sec = max(0, int((end_time - t_in).total_seconds()))
                hours = sec / 3600.0
                days = sec / 86400.0

                if not is_pending:
                    dropoff_dwell_seconds.append(sec)

                pkg_type = str(r.get("package_type") or ("Devolução" if "Return" in str(r.get("tag", "")) else "Drop-off (Postagem)"))
                m = DwellTimeMetric(
                    tracking_code=code,
                    package_type=pkg_type,
                    inbound_time=t_in,
                    outbound_time=t_out,
                    dwell_seconds=sec,
                    dwell_hours=round(hours, 2),
                    dwell_days=round(days, 2),
                    dwell_formatted=cls.format_dwell_seconds(sec),
                    tier_label=cls.get_tier_label(hours),
                    is_pending=is_pending,
                )
                metrics.append(m)

        # 2. Process Collection orders
        if df_collection is not None and not df_collection.empty:
            for _, r in df_collection.iterrows():
                code = str(r.get("tracking_code") or r.get("Tracking Number") or "").strip()
                if not code or code == "nan":
                    continue

                in_raw = r.get("inbound_time") or r.get("Check-in Time") or r.get("Received Time")
                out_raw = r.get("outbound_time") or r.get("Buyer Pickup Time") or r.get("Check-out Time")

                try:
                    t_in = pd.to_datetime(in_raw) if pd.notna(in_raw) and str(in_raw).strip() != "" else None
                except Exception:
                    t_in = None

                if t_in is None:
                    continue

                try:
                    t_out = pd.to_datetime(out_raw) if pd.notna(out_raw) and str(out_raw).strip() != "" else None
                except Exception:
                    t_out = None

                is_pending = (t_out is None)
                end_time = t_out if t_out is not None else now
                sec = max(0, int((end_time - t_in).total_seconds()))
                hours = sec / 3600.0
                days = sec / 86400.0

                if not is_pending:
                    collection_dwell_seconds.append(sec)

                m = DwellTimeMetric(
                    tracking_code=code,
                    package_type="Retirada (Comprador)",
                    inbound_time=t_in,
                    outbound_time=t_out,
                    dwell_seconds=sec,
                    dwell_hours=round(hours, 2),
                    dwell_days=round(days, 2),
                    dwell_formatted=cls.format_dwell_seconds(sec),
                    tier_label=cls.get_tier_label(hours),
                    is_pending=is_pending,
                )
                metrics.append(m)

        total_packages = len(metrics)
        completed_packages = len([m for m in metrics if not m.is_pending])
        pending_packages = total_packages - completed_packages

        # Compute averages
        avg_drop_sec = (sum(dropoff_dwell_seconds) / len(dropoff_dwell_seconds)) if dropoff_dwell_seconds else 0
        avg_coll_sec = (sum(collection_dwell_seconds) / len(collection_dwell_seconds)) if collection_dwell_seconds else 0

        all_completed_sec = dropoff_dwell_seconds + collection_dwell_seconds
        overall_avg_sec = (sum(all_completed_sec) / len(all_completed_sec)) if all_completed_sec else 0
        min_sec = min(all_completed_sec) if all_completed_sec else 0
        max_sec = max(all_completed_sec) if all_completed_sec else 0

        # Tier breakdown
        tier_counts = {t: 0 for t in ALL_DWELL_TIERS}
        for m in metrics:
            if m.tier_label in tier_counts:
                tier_counts[m.tier_label] += 1

        tier_percentages = {}
        for t, cnt in tier_counts.items():
            pct = round((cnt / total_packages) * 100.0, 1) if total_packages > 0 else 0.0
            tier_percentages[t] = pct

        # Sort longest dwelling packages
        sorted_longest = sorted(metrics, key=lambda x: x.dwell_seconds, reverse=True)[:15]

        return DwellTimeSummary(
            reference_month=reference_month,
            total_packages=total_packages,
            completed_packages=completed_packages,
            pending_packages=pending_packages,
            avg_dropoff_hours=round(avg_drop_sec / 3600.0, 1),
            avg_dropoff_formatted=cls.format_dwell_seconds(int(avg_drop_sec)),
            avg_collection_days=round(avg_coll_sec / 86400.0, 1),
            avg_collection_formatted=cls.format_dwell_seconds(int(avg_coll_sec)),
            overall_avg_formatted=cls.format_dwell_seconds(int(overall_avg_sec)),
            min_dwell_formatted=cls.format_dwell_seconds(min_sec),
            max_dwell_formatted=cls.format_dwell_seconds(max_sec),
            tier_counts=tier_counts,
            tier_percentages=tier_percentages,
            longest_packages=sorted_longest,
            all_metrics=metrics,
        )
