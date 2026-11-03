"""
Domain models for Shopee Drop-off Lead Time and Revenue processing.
Encapsulates operational (Drop-off Lead Time) and pooled financial metrics.
"""

from dataclasses import dataclass
from datetime import timedelta, date, datetime
from typing import Optional, Dict, Any, List

from config import (
    LABEL_TOTAL_PACKAGES_DROPOFF,
    LABEL_DISPATCHED_PACKAGES,
    LABEL_PENDING_PACKAGES,
    LABEL_AVG_LEAD_TIME_HHMMSS,
    LABEL_AVG_LEAD_TIME_MINUTES,
    LABEL_AVG_LEAD_TIME_HOURS,
    LABEL_MEDIAN_LEAD_TIME,
    LABEL_MIN_LEAD_TIME,
    LABEL_MAX_LEAD_TIME,
    LABEL_AVG_RAW_LEAD_TIME,
    LABEL_TOTAL_VOLUME_MOVED,
    LABEL_RETURN_COUNT,
    LABEL_RETURN_REVENUE,
    LABEL_POOLED_POSTAGEM_COUNT,
    LABEL_STANDARD_DROP_COUNT,
    LABEL_COLLECTION_COUNT,
    LABEL_TIER1_COUNT,
    LABEL_TIER1_REVENUE,
    LABEL_TIER2_COUNT,
    LABEL_TIER2_REVENUE,
    LABEL_TIER3_COUNT,
    LABEL_TIER3_REVENUE,
    LABEL_TIER4_COUNT,
    LABEL_TIER4_REVENUE,
    LABEL_POOLED_POSTAGEM_REVENUE,
    LABEL_TOTAL_REVENUE,
    LABEL_AVG_TICKET,
)


@dataclass(frozen=True)
class LeadTimeSummary:
    """
    Data transfer object representing operational dwell-time metrics for Drop-off packages.
    Lead time is NOT calculated for buyer collection orders.
    """
    total_packages: int
    dispatched_packages: int
    pending_packages: int
    average_business_time: Optional[timedelta]
    median_business_time: Optional[timedelta]
    min_business_time: Optional[timedelta]
    max_business_time: Optional[timedelta]
    average_business_minutes: float
    average_business_hours: float
    average_raw_24h_time: Optional[timedelta]

    def to_metrics_dictionary(
        self,
        formatted_avg: str,
        formatted_med: str,
        formatted_min: str,
        formatted_max: str,
        formatted_raw: str,
    ) -> Dict[str, Any]:
        """Returns ordered operational metrics in Portuguese."""
        return {
            LABEL_TOTAL_PACKAGES_DROPOFF: self.total_packages,
            LABEL_DISPATCHED_PACKAGES: self.dispatched_packages,
            LABEL_PENDING_PACKAGES: self.pending_packages,
            LABEL_AVG_LEAD_TIME_HHMMSS: formatted_avg,
            LABEL_AVG_LEAD_TIME_MINUTES: round(self.average_business_minutes, 2),
            LABEL_AVG_LEAD_TIME_HOURS: round(self.average_business_hours, 2),
            LABEL_MEDIAN_LEAD_TIME: formatted_med,
            LABEL_MIN_LEAD_TIME: formatted_min,
            LABEL_MAX_LEAD_TIME: formatted_max,
            LABEL_AVG_RAW_LEAD_TIME: formatted_raw,
        }


@dataclass(frozen=True)
class RevenueSummary:
    """
    Data transfer object representing pooled financial revenue metrics.
    Postagens (Vendedores) and Retiradas (Compradores) share the same tiered pricing brackets.
    Devoluções (Return/Refund) receive a fixed R$ 0,80 fee.
    """
    total_packages_moved: int
    return_count: int
    return_revenue: float
    standard_drop_count: int
    collection_count: int
    pooled_postagem_count: int
    tier1_count: int
    tier1_revenue: float
    tier2_count: int
    tier2_revenue: float
    tier3_count: int
    tier3_revenue: float
    tier4_count: int
    tier4_revenue: float
    pooled_postagem_revenue: float
    total_revenue: float
    average_ticket: float
    dispatched_drop_count: int = 0
    pending_drop_count: int = 0
    collected_count: int = 0
    pending_collection_count: int = 0
    total_dispatched_count: int = 0
    total_pending_count: int = 0
    inbound_drop_count: int = 0
    inbound_collection_count: int = 0
    inbound_total_count: int = 0

    def to_metrics_dictionary(self) -> Dict[str, Any]:
        """Returns ordered financial metrics in Portuguese formatted for currency."""
        metrics = {
            LABEL_TOTAL_VOLUME_MOVED: self.total_packages_moved,
            LABEL_RETURN_COUNT: self.return_count,
            LABEL_RETURN_REVENUE: f"R$ {self.return_revenue:.2f}",
            LABEL_POOLED_POSTAGEM_COUNT: self.pooled_postagem_count,
            LABEL_STANDARD_DROP_COUNT: self.standard_drop_count,
            LABEL_COLLECTION_COUNT: self.collection_count,
            LABEL_TIER1_COUNT: f"{self.tier1_count} unid.",
            LABEL_TIER1_REVENUE: f"R$ {self.tier1_revenue:.2f}",
        }
        if self.tier2_count > 0:
            metrics[LABEL_TIER2_COUNT] = f"{self.tier2_count} unid."
            metrics[LABEL_TIER2_REVENUE] = f"R$ {self.tier2_revenue:.2f}"
        if self.tier3_count > 0:
            metrics[LABEL_TIER3_COUNT] = f"{self.tier3_count} unid."
            metrics[LABEL_TIER3_REVENUE] = f"R$ {self.tier3_revenue:.2f}"
        if self.tier4_count > 0:
            metrics[LABEL_TIER4_COUNT] = f"{self.tier4_count} unid."
            metrics[LABEL_TIER4_REVENUE] = f"R$ {self.tier4_revenue:.2f}"

        metrics[LABEL_POOLED_POSTAGEM_REVENUE] = f"R$ {self.pooled_postagem_revenue:.2f}"
        metrics[LABEL_TOTAL_REVENUE] = f"R$ {self.total_revenue:.2f}"
        metrics[LABEL_AVG_TICKET] = f"R$ {self.average_ticket:.2f}"
        return metrics


@dataclass(frozen=True)
class WeeklyLeadTimeMetric:
    """
    Data transfer object representing operational Lead Time performance for a specific calendar week.
    `week_number` represents the sequential week within the month (Semana 1, Semana 2, etc.).
    `iso_week` preserves the underlying ISO calendar week for reference.
    """
    week_number: int
    year: int
    label: str
    date_range_str: str
    dispatched_count: int
    average_minutes: float
    average_formatted: str
    median_minutes: float
    median_formatted: str
    min_formatted: str
    max_formatted: str
    typical_truck_time: str
    iso_week: int = 0


@dataclass(frozen=True)
class HourlyVolumeMetric:
    """
    Data transfer object representing inbound package arrival frequency by hour of the day.
    Identifies seller rush hours and peak inflow.
    """
    hour_bin: str
    hour_start: int
    package_count: int
    percentage: float
    is_peak: bool


@dataclass(frozen=True)
class WeeklyComparisonSummary:
    """
    Comparison between two operational weeks to measure the impact of truck timetable adjustments.
    """
    week_a_label: str
    week_b_label: str
    lead_time_a: str
    lead_time_b: str
    delta_minutes: float
    percent_change: float
    is_improvement: bool
    summary_text: str


@dataclass(frozen=True)
class DailySamedayMetric:
    """
    Data transfer object representing daily Sameday performance (Shopee scorecard).
    Measures the percentage of packages received and dispatched on the same date.
    Formula: sameday_packages / total_dispatched_packages * 100
    """
    dispatch_date: date
    date_formatted: str
    weekday_name: str
    total_dispatched: int
    sameday_count: int
    prior_days_count: int
    sameday_percentage: float
    points: int
    tier_label: str
    is_eligible: bool
    status_note: str = ""


@dataclass(frozen=True)
class MonthlySamedaySummary:
    """
    Data transfer object representing consolidated monthly Sameday metrics.
    Aggregates performance across operational days and computes official Shopee SPX scorecard points.
    """
    total_dispatched: int
    total_sameday: int
    overall_percentage: float
    overall_points: int
    tier_label: str
    eligible_days_count: int
    target_met_days_count: int
    daily_metrics: List[DailySamedayMetric]


@dataclass
class DwellTimeMetric:
    """
    Represents the physical dwell time (tempo de permanência) of a single package inside the agency.
    Measures real elapsed calendar time from inbound arrival until outbound dispatch or buyer collection.
    """
    tracking_code: str
    package_type: str  # 'Drop-off (Postagem)', 'Devolução', 'Retirada (Comprador)'
    inbound_time: datetime
    outbound_time: Optional[datetime]
    dwell_seconds: int
    dwell_hours: float
    dwell_days: float
    dwell_formatted: str  # e.g. "04h 20m" or "2d 06h 15m"
    tier_label: str  # e.g. "Até 4 horas", "4h a 12h", "12h a 24h", "1 a 3 dias", "3 a 7 dias", "Mais de 7 dias"
    is_pending: bool  # True if package has arrived but not yet departed


@dataclass
class DwellTimeSummary:
    """
    Consolidated dwell time (tempo de permanência) metrics for a given period or reference month.
    """
    reference_month: Optional[str]
    total_packages: int
    completed_packages: int
    pending_packages: int
    avg_dropoff_hours: float
    avg_dropoff_formatted: str
    avg_collection_days: float
    avg_collection_formatted: str
    overall_avg_formatted: str
    min_dwell_formatted: str
    max_dwell_formatted: str
    tier_counts: Dict[str, int]
    tier_percentages: Dict[str, float]
    longest_packages: List[DwellTimeMetric]
    all_metrics: List[DwellTimeMetric]


