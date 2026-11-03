"""
Analytics and operational intelligence engine for Shopee Agency Pro.
Computes weekly Lead Time performance metrics, weekly comparisons,
and hourly inbound package volume distribution (flow curve).
"""

from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
import pandas as pd

from database.repository import PackageRepository
from models import (
    WeeklyLeadTimeMetric,
    HourlyVolumeMetric,
    WeeklyComparisonSummary,
    DailySamedayMetric,
    MonthlySamedaySummary,
    DwellTimeMetric,
    DwellTimeSummary,
)
from services.lead_time_calculator import LeadTimeCalculator
from services.sameday_calculator import SamedayCalculator
from services.schedule_manager import ScheduleManager
from services.dwell_time_calculator import DwellTimeCalculator


class AnalyticsEngine:
    """
    Service responsible for calculating operational analytics:
    - Weekly Drop-off Lead Time and truck pickup schedule impact.
    - Week-over-week comparisons with delta variance.
    - Hourly volume distribution of arriving packages.
    """

    def __init__(self, repository: Optional[PackageRepository] = None):
        self.repository = repository or PackageRepository()

    def get_available_months(self) -> List[str]:
        """Returns sorted list of distinct reference billing months (e.g. ['2026-09', '2026-08'])."""
        return self.repository.get_available_months()

    def compute_weekly_lead_time_metrics(
        self, reference_month: Optional[str] = None
    ) -> List[WeeklyLeadTimeMetric]:
        """
        Groups dispatched drop-off orders by calendar week and computes
        average/median Lead Time and typical truck collection hour.

        :param reference_month: Optional 'YYYY-MM' month filter. If None, considers all stored data.
        :return: List of WeeklyLeadTimeMetric sorted chronologically.
        """
        if reference_month:
            df = self.repository.get_month_dropoff_orders(reference_month)
        else:
            conn = self.repository.get_db_connection() if hasattr(self.repository, "get_db_connection") else None
            # Fetch all dropoff orders
            all_months = self.get_available_months()
            frames = [self.repository.get_month_dropoff_orders(m) for m in all_months]
            df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

        if df.empty:
            return []

        # Filter strictly for completed outbound drop-offs with valid business dwell time
        mask_dispatched = (
            df["outbound_time"].notna()
            & (df["outbound_time"].astype(str).str.strip() != "")
            & (df["outbound_time"].astype(str) != "nan")
            & (df["business_seconds"].notna())
        )
        df_valid = df[mask_dispatched].copy()
        if df_valid.empty:
            return []

        df_valid["inbound_dt"] = pd.to_datetime(df_valid["inbound_time"], errors="coerce")
        df_valid["outbound_dt"] = pd.to_datetime(df_valid["outbound_time"], errors="coerce")
        df_valid = df_valid[df_valid["inbound_dt"].notna() & df_valid["outbound_dt"].notna()]

        if df_valid.empty:
            return []

        # Use inbound date to establish the operational week the packages arrived
        iso_calendar = df_valid["inbound_dt"].dt.isocalendar()
        df_valid["year"] = iso_calendar.year
        df_valid["week"] = iso_calendar.week

        weekly_metrics: List[WeeklyLeadTimeMetric] = []
        grouped = df_valid.groupby(["year", "week"], sort=True)

        for week_idx, ((year, iso_week_num), group) in enumerate(grouped, start=1):
            count = len(group)
            avg_sec = float(group["business_seconds"].mean())
            med_sec = float(group["business_seconds"].median())
            min_sec = float(group["business_seconds"].min())
            max_sec = float(group["business_seconds"].max())

            avg_min = avg_sec / 60.0
            med_min = med_sec / 60.0

            avg_fmt = LeadTimeCalculator.format_timedelta(timedelta(seconds=int(avg_sec)))
            med_fmt = LeadTimeCalculator.format_timedelta(timedelta(seconds=int(med_sec)))
            min_fmt = LeadTimeCalculator.format_timedelta(timedelta(seconds=int(min_sec)))
            max_fmt = LeadTimeCalculator.format_timedelta(timedelta(seconds=int(max_sec)))

            # Date span in week
            min_date = group["inbound_dt"].min().strftime("%d/%m")
            max_date = group["inbound_dt"].max().strftime("%d/%m")
            date_range = f"{min_date} a {max_date}"

            # Compute typical truck pickup time in this week
            truck_times = group["outbound_dt"].dt.strftime("%H:%M")
            if not truck_times.empty:
                typical_truck = f"~{truck_times.mode()[0]}" if not truck_times.mode().empty else f"~{truck_times.iloc[0]}"
            else:
                typical_truck = "N/A"

            metric = WeeklyLeadTimeMetric(
                week_number=week_idx,
                year=int(year),
                label=f"Semana {week_idx} ({date_range})",
                date_range_str=date_range,
                dispatched_count=count,
                average_minutes=round(avg_min, 1),
                average_formatted=avg_fmt,
                median_minutes=round(med_min, 1),
                median_formatted=med_fmt,
                min_formatted=min_fmt,
                max_formatted=max_fmt,
                typical_truck_time=typical_truck,
                iso_week=int(iso_week_num),
            )
            weekly_metrics.append(metric)

        return weekly_metrics

    def compare_weeks(
        self, metric_a: WeeklyLeadTimeMetric, metric_b: WeeklyLeadTimeMetric
    ) -> WeeklyComparisonSummary:
        """
        Calculates delta variance between two operational weeks to measure truck schedule impact.

        :param metric_a: Baseline week (e.g. with previous truck timetable).
        :param metric_b: Target week (e.g. with new truck timetable).
        :return: WeeklyComparisonSummary with percentage change and diagnostic text.
        """
        delta_min = metric_b.average_minutes - metric_a.average_minutes
        if metric_a.average_minutes > 0:
            pct_change = (delta_min / metric_a.average_minutes) * 100.0
        else:
            pct_change = 0.0

        is_improvement = delta_min < 0

        # Format absolute delta in hours and minutes
        abs_delta = abs(delta_min)
        hrs = int(abs_delta // 60)
        mins = int(abs_delta % 60)
        delta_str = f"{hrs}h {mins}min" if hrs > 0 else f"{mins} min"

        if is_improvement:
            summary = (
                f"Melhoria operacional de {abs(pct_change):.1f}%! "
                f"O Lead Time médio reduziu em {delta_str} "
                f"(de {metric_a.average_formatted} para {metric_b.average_formatted}). "
                f"A alteração de horário do caminhão para {metric_b.typical_truck_time} acelerou a saída dos pacotes."
            )
        elif delta_min > 0:
            summary = (
                f"Aumento de {pct_change:.1f}% no tempo de permanência (+{delta_str}). "
                f"O Lead Time médio subiu de {metric_a.average_formatted} para {metric_b.average_formatted}. "
                f"O caminhão passando às {metric_b.typical_truck_time} resultou em pacotes esperando mais tempo."
            )
        else:
            summary = "Desempenho estável entre as semanas comparadas, sem alteração significativa no Lead Time médio."

        return WeeklyComparisonSummary(
            week_a_label=metric_a.label,
            week_b_label=metric_b.label,
            lead_time_a=metric_a.average_formatted,
            lead_time_b=metric_b.average_formatted,
            delta_minutes=round(delta_min, 1),
            percent_change=round(pct_change, 1),
            is_improvement=is_improvement,
            summary_text=summary,
        )

    def compute_hourly_volume_distribution(
        self,
        reference_month: Optional[str] = None,
        week_filter: Optional[int] = None,
        include_collection: bool = True,
    ) -> List[HourlyVolumeMetric]:
        """
        Computes the volume of packages received per hourly time slot (08:00 to 20:00).

        :param reference_month: Optional 'YYYY-MM' filter.
        :param week_filter: Optional ISO week number to analyze a specific week.
        :param include_collection: If True, combines Drop-off and Collection inbound packages.
        :return: List of HourlyVolumeMetric sorted by hour of the day.
        """
        if reference_month:
            df_drop = self.repository.get_month_dropoff_orders(reference_month)
            df_coll = self.repository.get_month_collection_orders(reference_month) if include_collection else pd.DataFrame()
        else:
            all_months = self.get_available_months()
            drop_frames = [self.repository.get_month_dropoff_orders(m) for m in all_months]
            coll_frames = [self.repository.get_month_collection_orders(m) for m in all_months] if include_collection else []
            df_drop = pd.concat(drop_frames, ignore_index=True) if drop_frames else pd.DataFrame()
            df_coll = pd.concat(coll_frames, ignore_index=True) if coll_frames else pd.DataFrame()

        # Combine inbound timestamps
        series_list = []
        if not df_drop.empty and "inbound_time" in df_drop.columns:
            s_drop = df_drop["inbound_time"].dropna().astype(str)
            s_drop = s_drop[s_drop.str.strip() != ""]
            series_list.append(s_drop)

        if include_collection and not df_coll.empty and "inbound_time" in df_coll.columns:
            s_coll = df_coll["inbound_time"].dropna().astype(str)
            s_coll = s_coll[s_coll.str.strip() != ""]
            series_list.append(s_coll)

        if not series_list:
            return []

        all_inbound = pd.concat(series_list, ignore_index=True)
        dt_inbound = pd.to_datetime(all_inbound, errors="coerce").dropna()

        if dt_inbound.empty:
            return []

        df_times = pd.DataFrame({"dt": dt_inbound})
        if week_filter is not None:
            df_times = df_times[df_times["dt"].dt.isocalendar().week == week_filter]

        if df_times.empty:
            return []

        total_packages = len(df_times)
        df_times["hour"] = df_times["dt"].dt.hour

        # Generate bins for operating hours 08:00 to 19:30 plus margin
        # Standard hourly slots: 8h, 9h, 10h, 11h, 12h, 13h, 14h, 15h, 16h, 17h, 18h, 19h
        hour_slots = list(range(8, 20))
        counts_by_hour = df_times.groupby("hour").size().to_dict()

        # Find top 3 peak hours for visual highlight
        sorted_counts = sorted(
            [(h, counts_by_hour.get(h, 0)) for h in hour_slots],
            key=lambda x: x[1],
            reverse=True,
        )
        peak_hours = {h for h, c in sorted_counts[:3] if c > 0}

        # Determine closing time for the slot label
        rule = ScheduleManager.get_current_rule()
        if reference_month:
            try:
                from datetime import date
                y, m = map(int, reference_month.split("-")[:2])
                rule = ScheduleManager.get_rule_for_date(date(y, m, 15))
            except Exception:
                pass
        close_str = rule.weekday_close

        metrics: List[HourlyVolumeMetric] = []
        for h in hour_slots:
            count = counts_by_hour.get(h, 0)
            pct = (count / total_packages) * 100.0 if total_packages > 0 else 0.0
            h_label = f"{h:02d}:00 às {h+1:02d}:00" if h < 19 else f"19:00 às {close_str}"
            metrics.append(
                HourlyVolumeMetric(
                    hour_bin=h_label,
                    hour_start=h,
                    package_count=count,
                    percentage=round(pct, 1),
                    is_peak=(h in peak_hours),
                )
            )

        return metrics

    def get_hourly_summary_insights(
        self, hourly_metrics: List[HourlyVolumeMetric]
    ) -> Dict[str, Any]:
        """
        Generates tactical insights and truck schedule recommendations based on inflow curve.
        """
        if not hourly_metrics:
            return {
                "peak_bin": "N/A",
                "peak_count": 0,
                "peak_pct": 0.0,
                "afternoon_pct": 0.0,
                "recommendation": "Sem dados suficientes para gerar diagnóstico.",
            }

        peak_metric = max(hourly_metrics, key=lambda m: m.package_count)
        total_count = sum(m.package_count for m in hourly_metrics)

        # Packages arriving at or after 14:00
        afternoon_count = sum(m.package_count for m in hourly_metrics if m.hour_start >= 14)
        afternoon_pct = (afternoon_count / total_count * 100.0) if total_count > 0 else 0.0

        if afternoon_pct >= 60.0:
            rec = (
                f"Concentração vespertina: {afternoon_pct:.1f}% dos pacotes chegam a partir das 14h00. "
                f"O pico máximo de fluxo é das {peak_metric.hour_bin} ({peak_metric.package_count} pacotes). "
                f"Para obter o menor Lead Time útil, a passagem do caminhão deve ser agendada idealmente após as 17h30."
            )
        else:
            rec = (
                f"Distribuição uniforme: pico principal das {peak_metric.hour_bin} "
                f"com {peak_metric.package_count} pacotes ({peak_metric.percentage:.1f}%). "
                f"Ajustar a coleta para o final do período de maior afluência garante agilidade no despacho."
            )

        return {
            "peak_bin": peak_metric.hour_bin,
            "peak_count": peak_metric.package_count,
            "peak_pct": peak_metric.percentage,
            "afternoon_pct": round(afternoon_pct, 1),
            "recommendation": rec,
        }

    def compute_sameday_summary(
        self, reference_month: Optional[str] = None
    ) -> MonthlySamedaySummary:
        """
        Computes day-by-day and monthly consolidated Sameday performance and Shopee scorecard points.

        :param reference_month: Optional 'YYYY-MM' month filter.
        :return: MonthlySamedaySummary containing overall points and daily metrics.
        """
        if reference_month:
            df = self.repository.get_month_dropoff_orders(reference_month)
        else:
            all_months = self.get_available_months()
            frames = [self.repository.get_month_dropoff_orders(m) for m in all_months]
            df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

        if df.empty:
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

        daily_metrics = SamedayCalculator.calculate_daily_metrics(df)
        return SamedayCalculator.calculate_monthly_summary(daily_metrics)

    def compute_dwell_time_summary(
        self, reference_month: Optional[str] = None
    ) -> DwellTimeSummary:
        """
        Computes physical dwell time (tempo de permanência) metrics for packages inside the agency.

        :param reference_month: Optional 'YYYY-MM' month filter.
        :return: DwellTimeSummary object with averages, distribution, and longest-staying packages.
        """
        if reference_month:
            df_drop = self.repository.get_month_dropoff_orders(reference_month)
            df_coll = self.repository.get_month_collection_orders(reference_month)
        else:
            all_months = self.get_available_months()
            drop_frames = [self.repository.get_month_dropoff_orders(m) for m in all_months]
            coll_frames = [self.repository.get_month_collection_orders(m) for m in all_months]
            df_drop = pd.concat(drop_frames, ignore_index=True) if drop_frames else pd.DataFrame()
            df_coll = pd.concat(coll_frames, ignore_index=True) if coll_frames else pd.DataFrame()

        return DwellTimeCalculator.calculate_summary(df_drop, df_coll, reference_month=reference_month)

