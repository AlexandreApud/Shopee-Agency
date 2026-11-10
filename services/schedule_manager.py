"""
Operating Schedule Manager module for Shopee Agency Pro.
Manages agency business hours (opening and closing times) across weekdays, Saturdays, and Sundays.
Supports persistent configuration and time transitions (e.g. 08:00 to 19:30 historically, and 08:00 to 20:00 currently).
"""

import json
from datetime import datetime, date, time, timedelta
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any
from dataclasses import dataclass, asdict

from config import DATA_DIR, WEEKDAY_OPEN_TIME, WEEKDAY_CLOSE_TIME, SATURDAY_OPEN_TIME, SATURDAY_CLOSE_TIME

CONFIG_FILE = DATA_DIR / "agency_schedule.json"


@dataclass
class ScheduleRule:
    """Represents an agency operational schedule rule with an optional effective start date."""
    name: str
    effective_from: Optional[str]  # 'YYYY-MM-DD' or None (baseline / past)
    weekday_open: str = "08:00"
    weekday_close: str = "20:00"
    saturday_open: str = "09:00"
    saturday_close: str = "15:00"
    sunday_closed: bool = True

    def get_effective_date(self) -> Optional[date]:
        """Parses effective_from into a date object if present."""
        if self.effective_from:
            try:
                return datetime.strptime(self.effective_from, "%Y-%m-%d").date()
            except Exception:
                pass
        return None

    def get_time(self, time_str: str) -> time:
        """Parses 'HH:MM' string into time object."""
        try:
            parts = time_str.strip().split(":")
            return time(int(parts[0]), int(parts[1]))
        except Exception:
            return time(0, 0)


class ScheduleManager:
    """
    Manages agency working schedule rules, persistence, and date-specific operational windows.
    """

    _cached_rules: Optional[List[ScheduleRule]] = None

    @classmethod
    def get_default_rules(cls) -> List[ScheduleRule]:
        """
        Returns the initial default schedule rules:
        - Historical baseline (up to 2026-10-31): Seg-Sex 08:00 to 19:30, Sáb 09:00 to 15:00
        - Current rule (from 2026-11-01 onwards): Seg-Sex 08:00 to 20:00, Sáb 09:00 to 15:00
        """
        return [
            ScheduleRule(
                name="Horário Histórico (Até 31/10/2026)",
                effective_from=None,
                weekday_open="08:00",
                weekday_close="19:30",
                saturday_open="09:00",
                saturday_close="15:00",
                sunday_closed=True,
            ),
            ScheduleRule(
                name="Horário Vigente (A partir de 01/11/2026)",
                effective_from="2026-11-01",
                weekday_open="08:00",
                weekday_close="20:00",
                saturday_open="08:00",
                saturday_close="15:00",
                sunday_closed=True,
            ),
        ]

    @classmethod
    def load_rules(cls, force_reload: bool = False) -> List[ScheduleRule]:
        """
        Loads schedule rules from disk JSON cache or initializes defaults.
        """
        if cls._cached_rules is not None and not force_reload:
            return cls._cached_rules

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                rules = [ScheduleRule(**item) for item in data.get("rules", [])]
                if rules:
                    cls._cached_rules = rules
                    return cls._cached_rules
            except Exception:
                pass

        # Fallback to default rules and save to disk
        defaults = cls.get_default_rules()
        cls._cached_rules = defaults
        cls.save_rules(defaults)
        return cls._cached_rules

    @classmethod
    def save_rules(cls, rules: List[ScheduleRule]) -> None:
        """
        Persists schedule rules list to JSON file.
        """
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls._cached_rules = rules
        try:
            payload = {"rules": [asdict(r) for r in rules]}
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    @classmethod
    def get_rule_for_date(cls, target_date: date) -> ScheduleRule:
        """
        Finds the matching ScheduleRule for a specific calendar date.
        Selects the rule with the highest effective_from <= target_date.
        """
        rules = cls.load_rules()
        matched_rule = rules[0]
        max_effective_date = None

        for rule in rules:
            eff_date = rule.get_effective_date()
            if eff_date is None:
                # Baseline rule matches if no more specific rule has taken effect yet
                if max_effective_date is None:
                    matched_rule = rule
            elif target_date >= eff_date:
                if max_effective_date is None or eff_date >= max_effective_date:
                    max_effective_date = eff_date
                    matched_rule = rule

        return matched_rule

    @classmethod
    def get_current_rule(cls) -> ScheduleRule:
        """
        Returns the latest / active schedule rule.
        """
        rules = cls.load_rules()
        if not rules:
            return cls.get_default_rules()[-1]
        # Return rule with latest effective date or last in list
        return rules[-1]

    @classmethod
    def get_window_for_date(cls, target_date: date) -> Optional[Tuple[datetime, datetime]]:
        """
        Computes the operational opening and closing datetimes for a given calendar date.
        """
        rule = cls.get_rule_for_date(target_date)
        weekday = target_date.weekday()  # 0=Monday ... 5=Saturday, 6=Sunday

        if weekday < 5:
            # Monday to Friday
            start_t = rule.get_time(rule.weekday_open)
            close_t = rule.get_time(rule.weekday_close)
            return datetime.combine(target_date, start_t), datetime.combine(target_date, close_t)
        elif weekday == 5:
            # Saturday
            start_t = rule.get_time(rule.saturday_open)
            close_t = rule.get_time(rule.saturday_close)
            return datetime.combine(target_date, start_t), datetime.combine(target_date, close_t)
        else:
            # Sunday
            if rule.sunday_closed:
                return None
            return None

    @classmethod
    def format_current_summary(cls) -> str:
        """
        Returns a concise summary string of the active schedule for UI presentation.
        Example: 'Seg-Sex 08:00–20:00 | Sáb 09:00–15:00'
        """
        rule = cls.get_current_rule()
        return f"Seg-Sex {rule.weekday_open}–{rule.weekday_close} | Sáb {rule.saturday_open}–{rule.saturday_close}"

    @classmethod
    def format_summary_for_date(cls, target_date: date) -> str:
        """
        Returns a concise summary string of the schedule rule applicable to a specific date.
        """
        rule = cls.get_rule_for_date(target_date)
        return f"Seg-Sex {rule.weekday_open}–{rule.weekday_close} | Sáb {rule.saturday_open}–{rule.saturday_close}"

    @classmethod
    def format_summary_for_month(cls, reference_month: Optional[str]) -> str:
        """
        Returns summary for a reference month (e.g. '2026-10' or '2026-11').
        """
        if not reference_month:
            return cls.format_current_summary()
        try:
            year, month = map(int, reference_month.split("-")[:2])
            sample_date = date(year, month, 15)
            return cls.format_summary_for_date(sample_date)
        except Exception:
            return cls.format_current_summary()

    @classmethod
    def update_schedule(
        cls,
        weekday_open: str,
        weekday_close: str,
        saturday_open: str,
        saturday_close: str,
        effective_from_month: Optional[str] = None,
        apply_to_all: bool = False,
    ) -> ScheduleRule:
        """
        Updates the agency schedule.
        If apply_to_all is True, sets this as the universal rule across all historical dates.
        Otherwise, establishes or updates the rule effective from effective_from_month (e.g. '2026-11').
        """
        rules = cls.load_rules(force_reload=True)

        if apply_to_all:
            single_rule = ScheduleRule(
                name="Horário Geral da Agência",
                effective_from=None,
                weekday_open=weekday_open,
                weekday_close=weekday_close,
                saturday_open=saturday_open,
                saturday_close=saturday_close,
                sunday_closed=True,
            )
            cls.save_rules([single_rule])
            return single_rule

        # Effective date calculation
        eff_str = None
        if effective_from_month and "-" in effective_from_month:
            eff_str = f"{effective_from_month}-01"
        else:
            eff_str = "2026-11-01"

        # Check if a rule for this effective date already exists
        updated = False
        new_rules = []
        for r in rules:
            if r.effective_from == eff_str:
                r.weekday_open = weekday_open
                r.weekday_close = weekday_close
                r.saturday_open = saturday_open
                r.saturday_close = saturday_close
                updated = True
            new_rules.append(r)

        if not updated:
            new_rule = ScheduleRule(
                name=f"Horário Vigente (A partir de {eff_str})",
                effective_from=eff_str,
                weekday_open=weekday_open,
                weekday_close=weekday_close,
                saturday_open=saturday_open,
                saturday_close=saturday_close,
                sunday_closed=True,
            )
            new_rules.append(new_rule)

        # Sort rules so baseline (None) is first, followed by chronologically sorted effective dates
        new_rules.sort(key=lambda x: x.get_effective_date() or date(1900, 1, 1))
        cls.save_rules(new_rules)
        return cls.get_current_rule()
