"""DC30 scheduled T+1 exit instruction, in exchange-local time.

A minute is stamped at its end. Historical rankings and settled trades remain
immutable. Carryovers already blocked on their original exit day retain the
established next-session liquidation rule.
"""
from datetime import datetime, timedelta, time

TIMEZONE = "Asia/Shanghai"
LEGACY_EXIT_CLOCK = "10:00"
AFTERNOON_EXIT_CLOCK = "13:01"
CURRENT_EXIT_CLOCK = "10:19"
SUPPORTED_CLOCKS = (LEGACY_EXIT_CLOCK, AFTERNOON_EXIT_CLOCK, CURRENT_EXIT_CLOCK)
# Use U (the planned exit trading date), regardless of when the ranking was frozen.
AFTERNOON_FROM = "20261207"
EFFECTIVE_DATE = "20261214"

def first_bar_end(clock: str) -> str:
    """Return the minute end label for a continuous-session instruction HH:MM."""
    if not isinstance(clock, str) or len(clock) != 5:
        raise ValueError("expected an exchange-local HH:MM")
    start = datetime.strptime(clock, "%H:%M")
    if start.strftime("%H:%M") != clock or not (
        time(9, 30) <= start.time() < time(11, 30) or
        time(13, 0) <= start.time() < time(14, 57)
    ):
        raise ValueError("instruction must be in continuous trading hours")
    return (start + timedelta(minutes=1)).strftime("%H:%M")

FIRST_BAR_END = first_bar_end(CURRENT_EXIT_CLOCK)

def policy_for_exit_date(planned_exit_date: str) -> str:
    """Choose the scheduled instruction for U. The caller supplies an actual session."""
    if not isinstance(planned_exit_date, str) or len(planned_exit_date) != 8 or not planned_exit_date.isascii() or not planned_exit_date.isdigit():
        raise ValueError("planned exit date must be YYYYMMDD")
    datetime.strptime(planned_exit_date, "%Y%m%d")
    if planned_exit_date >= EFFECTIVE_DATE:
        return CURRENT_EXIT_CLOCK
    return AFTERNOON_EXIT_CLOCK if planned_exit_date >= AFTERNOON_FROM else LEGACY_EXIT_CLOCK

def planned_exit_fields(planned_exit_date: str) -> dict:
    clock = policy_for_exit_date(planned_exit_date)
    return {"planned_exit_clock": clock, "exit_timezone": TIMEZONE,
            "first_exit_bar_end": first_bar_end(clock)}

def exit_evidence_matches(event: dict, planned_exit_date: str, *, instruction_clock: str | None = None) -> bool:
    """Validate attribution of a *closed* return; never infer a new-clock fill from its date."""
    clock = policy_for_exit_date(planned_exit_date)
    if instruction_clock is not None:
        if instruction_clock not in SUPPORTED_CLOCKS:
            raise ValueError("unsupported historical instruction clock")
        clock = instruction_clock  # Explicit counterfactual training/replay; no change to scheduled policy.
    if event['exit_date'] < planned_exit_date:
        return False
    tag = event.get('planned_exit_clock')
    if tag is None and clock == LEGACY_EXIT_CLOCK:
        return True  # Frozen legacy ledgers did not record their sole supported instruction.
    if tag != clock:
        return False
    # Bar end and observed execution clock are distinct units. A 13:01 end stamp
    # belongs to the minute preceding the 13:01 instruction and is ineligible.
    same_day = event['exit_date'] == planned_exit_date
    start = clock if same_day else "09:30"
    seen = False
    for key, earliest in (('exit_bar_end', first_bar_end(start)), ('exit_clock', start)):
        value = event.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            return False
        fmt = '%H:%M:%S' if len(value) == 8 else '%H:%M'
        try:
            stamp = datetime.strptime(value, fmt)
        except ValueError:
            return False
        h = stamp.strftime('%H:%M')
        if stamp.strftime(fmt) != value or h < earliest:
            return False
        close_auction = h == '15:00' and stamp.second == 0
        if key == 'exit_bar_end':
            if stamp.second != 0 or not (close_auction or '09:31' <= h <= '11:30' or '13:01' <= h <= '14:57'):
                return False
        elif not (close_auction or '09:30' <= h < '11:30' or '13:00' <= h < '14:57'):
            return False
        seen = True
    return seen or clock == LEGACY_EXIT_CLOCK
