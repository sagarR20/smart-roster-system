from collections import defaultdict
from datetime import date, datetime

from db import execute_write, get_connection, query_all
from validator import (
    get_holidays_map,
    get_month_dates,
    required_staff_for_rule,
    simulate_unavailability_impact,
    suggest_backups,
    validate_month_roster,
)


def _month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def log_change_event(
    year: int, month: int, event_type: str, summary: str, notify_targets: str = ""
) -> None:
    """Append an entry to the roster change & notification audit log."""
    execute_write(
        """
        INSERT INTO change_logs (month_key, created_at, event_type, summary, notify_targets)
        VALUES (?, ?, ?, ?, ?);
        """,
        (_month_key(year, month), _now_str(), event_type, summary, notify_targets),
    )


def get_roster_approval_status(year: int, month: int) -> dict:
    """Return DRAFT or PUBLISHED status for the given month."""
    rows = query_all(
        "SELECT * FROM roster_approvals WHERE month_key = ?;",
        (_month_key(year, month),),
    )
    if rows:
        return rows[0]
    return {
        "month_key": _month_key(year, month),
        "status": "DRAFT",
        "updated_by": "System",
        "updated_at": "Not published yet",
    }


def set_roster_approval_status(
    year: int, month: int, status: str, updated_by: str = "Operations Manager"
) -> dict:
    """Toggle a month's roster between DRAFT and PUBLISHED and log the action."""
    mk = _month_key(year, month)
    ts = _now_str()
    execute_write(
        """
        INSERT INTO roster_approvals (month_key, status, updated_by, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(month_key) DO UPDATE SET
            status = excluded.status,
            updated_by = excluded.updated_by,
            updated_at = excluded.updated_at;
        """,
        (mk, status, updated_by, ts),
    )
    notify = "All Pod Leads & Active Agents" if status == "PUBLISHED" else "Operations Manager"
    log_change_event(
        year,
        month,
        f"ROSTER_{status}",
        f"Roster for {mk} marked as {status} by {updated_by}.",
        notify_targets=notify,
    )
    return get_roster_approval_status(year, month)


def get_change_logs(year: int, month: int, limit: int = 30) -> list[dict]:
    """Return the most recent change and notification log entries for a month."""
    return query_all(
        """
        SELECT * FROM change_logs
        WHERE month_key = ?
        ORDER BY id DESC
        LIMIT ?;
        """,
        (_month_key(year, month), limit),
    )


def _get_pod_lead_for_employee(employee_id: int) -> str:
    """Find the Pod Lead's name for a given employee (used for notification alerts)."""
    rows = query_all(
        """
        SELECT lead.name
        FROM employees e
        JOIN employees lead ON lead.pod_id = e.pod_id AND lead.role = 'Pod Lead'
        WHERE e.id = ?
        LIMIT 1;
        """,
        (employee_id,),
    )
    return rows[0]["name"] if rows else "Pod Lead"


def _build_schedule_in_memory(
    year: int,
    month: int,
    strategy: str = "coverage_first",
    preserve_manual_overrides: bool = False,
) -> tuple[dict, dict, dict]:
    """
    Core scheduling solver that builds a full monthly schedule in memory.
    Strategies:
      - 'coverage_first': Prioritizes zero blackouts & minimum staffing over preferred off days.
      - 'preference_first': Honors employee preferred weekly offs & fairness first.
    Returns (schedule_map, notes_map, manual_overrides).
    """
    dates = get_month_dates(year, month)
    start_str, end_str = dates[0].isoformat(), dates[-1].isoformat()
    holidays_map = get_holidays_map()

    employees = query_all(
        """
        SELECT * FROM employees
        WHERE is_active = 1
        ORDER BY pod_id, role DESC, id;
        """
    )
    rules = query_all("SELECT * FROM brand_process_rules;")
    rule_by_bp = {(r["brand_id"], r["process_id"]): r for r in rules}

    assignments = query_all("SELECT * FROM assignments;")
    emp_to_bps = defaultdict(list)
    bp_to_emps = defaultdict(list)
    for a in assignments:
        bp = (a["brand_id"], a["process_id"])
        emp_to_bps[a["employee_id"]].append(bp)
        bp_to_emps[bp].append(a["employee_id"])

    leaves = query_all(
        """
        SELECT * FROM employee_leaves
        WHERE leave_date BETWEEN ? AND ? AND status = 'APPROVED';
        """,
        (start_str, end_str),
    )
    leave_map = {(lv["leave_date"], lv["employee_id"]): lv for lv in leaves}

    manual_overrides = {}
    if preserve_manual_overrides:
        override_rows = query_all(
            """
            SELECT * FROM roster_entries
            WHERE roster_date BETWEEN ? AND ? AND is_manual_override = 1;
            """,
            (start_str, end_str),
        )
        for row in override_rows:
            manual_overrides[(row["roster_date"], row["employee_id"])] = row

    schedule = {}
    notes_map = {}

    # Stage 1 & 2: Lock manual overrides, approved leaves, and applicable public holidays
    for day in dates:
        date_str = day.isoformat()
        is_holiday = date_str in holidays_map

        for emp in employees:
            eid = emp["id"]

            if (date_str, eid) in manual_overrides:
                ov = manual_overrides[(date_str, eid)]
                schedule[(date_str, eid)] = ov["status"]
                notes_map[(date_str, eid)] = ov["notes"] or "Manual override preserved"
                continue

            if (date_str, eid) in leave_map:
                lv = leave_map[(date_str, eid)]
                schedule[(date_str, eid)] = lv["leave_type"]
                notes_map[(date_str, eid)] = lv["notes"] or lv["leave_type"]
                continue

            if is_holiday:
                needs_work_on_holiday = False
                for bp in emp_to_bps.get(eid, []):
                    rule = rule_by_bp.get(bp)
                    if rule and required_staff_for_rule(rule, day, holidays_map) > 0:
                        needs_work_on_holiday = True
                        break
                if not needs_work_on_holiday:
                    schedule[(date_str, eid)] = "PUBLIC_HOLIDAY"
                    notes_map[(date_str, eid)] = holidays_map[date_str]
                    continue

            schedule[(date_str, eid)] = "WORKING"
            notes_map[(date_str, eid)] = ""

    # Stage 3: Place Weekly Offs according to chosen strategy
    weeks = defaultdict(list)
    for day in dates:
        weeks[day.isocalendar()[:2]].append(day)

    def working_count(bp: tuple[int, int], date_str: str) -> int:
        return sum(
            1 for emp_id in bp_to_emps.get(bp, []) if schedule.get((date_str, emp_id)) == "WORKING"
        )

    def employee_sort_key(emp: dict) -> tuple:
        eid = emp["id"]
        shared_teammates = sum(
            max(0, len(bp_to_emps[bp]) - 1) for bp in emp_to_bps.get(eid, [])
        )
        return (emp["pod_id"], -shared_teammates, emp["id"])

    ordered_employees = sorted(employees, key=employee_sort_key)

    for _, week_days in sorted(weeks.items()):
        is_full_operational_week = len(week_days) >= 5
        pod_day_offs = defaultdict(int)

        for emp in ordered_employees:
            eid = emp["id"]
            pod_id = emp["pod_id"]

            if any(schedule.get((d.isoformat(), eid)) == "WEEKLY_OFF" for d in week_days):
                continue

            candidate_days = [
                d
                for d in week_days
                if schedule.get((d.isoformat(), eid)) == "WORKING"
                and (d.isoformat(), eid) not in manual_overrides
            ]
            if not candidate_days:
                continue

            working_days_this_week = sum(
                1 for d in week_days if schedule.get((d.isoformat(), eid)) == "WORKING"
            )
            must_assign_off = is_full_operational_week or (
                working_days_this_week > emp["max_days_per_week"]
            )

            scored_days = []
            for d in candidate_days:
                d_str = d.isoformat()
                blackouts_added = 0
                understaff_added = 0

                for bp in emp_to_bps.get(eid, []):
                    rule = rule_by_bp.get(bp)
                    if not rule:
                        continue
                    req = required_staff_for_rule(rule, d, holidays_map)
                    if req <= 0:
                        continue
                    after_staff = working_count(bp, d_str) - 1
                    if after_staff < req:
                        if after_staff == 0:
                            blackouts_added += 1
                        else:
                            understaff_added += 1

                pref_penalty = 0 if d.weekday() == emp["preferred_weekly_off"] else 1
                fairness_penalty = pod_day_offs[(pod_id, d_str)]

                if strategy == "preference_first":
                    score = (
                        pref_penalty,
                        fairness_penalty,
                        blackouts_added,
                        understaff_added,
                        d.weekday(),
                    )
                else:
                    # Default: coverage_first
                    score = (
                        blackouts_added,
                        understaff_added,
                        pref_penalty,
                        fairness_penalty,
                        d.weekday(),
                    )

                scored_days.append((score, blackouts_added, understaff_added, pref_penalty, d))

            scored_days.sort(key=lambda item: item[0])
            _, best_blackouts, best_understaff, best_pref_pen, best_day = scored_days[0]

            if not must_assign_off:
                if not (best_blackouts == 0 and best_understaff == 0 and best_pref_pen == 0):
                    continue

            best_date_str = best_day.isoformat()
            schedule[(best_date_str, eid)] = "WEEKLY_OFF"
            notes_map[(best_date_str, eid)] = (
                "Preferred weekly off"
                if best_day.weekday() == emp["preferred_weekly_off"]
                else f"Shifted weekly off ({strategy})"
            )
            pod_day_offs[(pod_id, best_date_str)] += 1

    return schedule, notes_map, manual_overrides


def _evaluate_in_memory_schedule(year: int, month: int, schedule: dict) -> dict:
    """Score an in-memory candidate schedule without writing to SQLite (for Plan Comparison)."""
    dates = get_month_dates(year, month)
    start_str, end_str = dates[0].isoformat(), dates[-1].isoformat()
    holidays_map = get_holidays_map()

    employees = query_all("SELECT * FROM employees WHERE is_active = 1;")
    rules = query_all("SELECT * FROM brand_process_rules;")
    assignments = query_all("SELECT * FROM assignments;")
    bp_to_emps = defaultdict(list)
    for a in assignments:
        bp_to_emps[(a["brand_id"], a["process_id"])].append(a["employee_id"])

    temp_covers = query_all(
        "SELECT * FROM temporary_covers WHERE cover_date BETWEEN ? AND ?;",
        (start_str, end_str),
    )
    covers_map = defaultdict(list)
    for tc in temp_covers:
        covers_map[(tc["cover_date"], tc["brand_id"], tc["process_id"])].append(tc["employee_id"])

    total_required = 0
    covered = 0
    coverage_gaps = 0
    understaffed = 0

    for day in dates:
        d_str = day.isoformat()
        for rule in rules:
            req = required_staff_for_rule(rule, day, holidays_map)
            if req == 0:
                continue
            total_required += 1
            bp = (rule["brand_id"], rule["process_id"])
            primary_w = {eid for eid in bp_to_emps.get(bp, []) if schedule.get((d_str, eid)) == "WORKING"}
            cover_w = {
                cid for cid in covers_map.get((d_str, rule["brand_id"], rule["process_id"]), [])
                if schedule.get((d_str, cid)) == "WORKING"
            }
            actual = len(primary_w | cover_w)
            if actual >= req:
                covered += 1
            elif actual == 0:
                coverage_gaps += 1
            else:
                understaffed += 1

    pref_overrides = 0
    for emp in employees:
        for day in dates:
            if (
                schedule.get((day.isoformat(), emp["id"])) == "WORKING"
                and day.weekday() == emp["preferred_weekly_off"]
            ):
                pref_overrides += 1

    cov_pct = round((covered / total_required) * 100, 1) if total_required else 100.0
    return {
        "coverage_pct": cov_pct,
        "covered_slots": covered,
        "total_required_slots": total_required,
        "coverage_gaps": coverage_gaps,
        "understaffed": understaffed,
        "total_critical_gaps": coverage_gaps + understaffed,
        "preference_overrides": pref_overrides,
    }


def compare_roster_plans(year: int, month: int) -> dict:
    """
    Compare Plan A (Coverage-First) vs. Plan B (Preference & Fairness-First) in memory
    so an operations manager can inspect exact trade-offs before generating.
    """
    sched_a, _, _ = _build_schedule_in_memory(year, month, strategy="coverage_first")
    sched_b, _, _ = _build_schedule_in_memory(year, month, strategy="preference_first")

    metrics_a = _evaluate_in_memory_schedule(year, month, sched_a)
    metrics_b = _evaluate_in_memory_schedule(year, month, sched_b)

    return {
        "plan_a": {
            "key": "coverage_first",
            "title": "Plan A: Coverage-First (Recommended)",
            "description": "Prioritizes client SLAs first; shifts weekly offs when needed to prevent brand blackouts.",
            **metrics_a,
        },
        "plan_b": {
            "key": "preference_first",
            "title": "Plan B: Preference & Fairness-First",
            "description": "Honors employees' preferred weekly-off days first, accepting higher backup needs.",
            **metrics_b,
        },
    }


def generate_monthly_roster(
    year: int,
    month: int,
    preserve_manual_overrides: bool = False,
    strategy: str = "coverage_first",
) -> dict:
    """Generate a full monthly roster, save it to SQLite, and return the validation report."""
    dates = get_month_dates(year, month)
    start_str, end_str = dates[0].isoformat(), dates[-1].isoformat()

    schedule, notes_map, manual_overrides = _build_schedule_in_memory(
        year, month, strategy=strategy, preserve_manual_overrides=preserve_manual_overrides
    )

    with get_connection() as conn:
        if preserve_manual_overrides:
            conn.execute(
                """
                DELETE FROM roster_entries
                WHERE roster_date BETWEEN ? AND ? AND is_manual_override = 0;
                """,
                (start_str, end_str),
            )
        else:
            conn.execute(
                "DELETE FROM roster_entries WHERE roster_date BETWEEN ? AND ?;",
                (start_str, end_str),
            )

        rows_to_insert = [
            (
                d_str,
                eid,
                status,
                1 if (d_str, eid) in manual_overrides else 0,
                notes_map.get((d_str, eid), ""),
            )
            for (d_str, eid), status in schedule.items()
        ]
        conn.executemany(
            """
            INSERT OR REPLACE INTO roster_entries
            (roster_date, employee_id, status, is_manual_override, notes)
            VALUES (?, ?, ?, ?, ?);
            """,
            rows_to_insert,
        )
        conn.commit()

    log_change_event(
        year,
        month,
        "ROSTER_GENERATED",
        f"Generated {_month_key(year, month)} roster using '{strategy}' strategy.",
        notify_targets="Operations Manager",
    )
    return validate_month_roster(year, month)


def auto_fill_backup_covers(
    year: int, month: int, max_covers_per_emp_per_day: int = 2
) -> dict:
    """
    Automatically assign optimal working backup covers for every open coverage gap
    or understaffed process in the month, respecting a daily per-employee backup cap.
    """
    report = validate_month_roster(year, month)
    gaps = [c for c in report["conflicts"] if c["category"] in ("COVERAGE_GAP", "UNDERSTAFFED")]

    # Track how many temporary covers each employee already holds per date
    dates = get_month_dates(year, month)
    existing_covers = query_all(
        "SELECT cover_date, employee_id FROM temporary_covers WHERE cover_date BETWEEN ? AND ?;",
        (dates[0].isoformat(), dates[-1].isoformat()),
    )
    emp_day_cover_count = defaultdict(int)
    for tc in existing_covers:
        emp_day_cover_count[(tc["cover_date"], tc["employee_id"])] += 1

    assigned_count = 0
    for gap in gaps:
        shortage = max(1, gap["required"] - gap["actual"])
        candidates = suggest_backups(gap["brand_id"], gap["process_id"], gap["date"], limit=10)

        filled_here = 0
        for cand in candidates:
            if filled_here >= shortage:
                break
            cid = cand["employee_id"]
            if emp_day_cover_count[(gap["date"], cid)] >= max_covers_per_emp_per_day:
                continue

            execute_write(
                """
                INSERT OR IGNORE INTO temporary_covers
                (cover_date, brand_id, process_id, employee_id, notes)
                VALUES (?, ?, ?, ?, ?);
                """,
                (
                    gap["date"],
                    gap["brand_id"],
                    gap["process_id"],
                    cid,
                    f"Auto-filled backup ({cand['role']}, fit score {cand['score']})",
                ),
            )
            emp_day_cover_count[(gap["date"], cid)] += 1
            filled_here += 1
            assigned_count += 1

    new_validation = validate_month_roster(year, month)
    log_change_event(
        year,
        month,
        "AUTO_FILL_BACKUPS",
        f"Auto-assigned {assigned_count} optimal 1-day backup cover(s). "
        f"Coverage is now {new_validation['summary']['coverage_pct']}%.",
        notify_targets="Pod Leads & Assigned Backup Staff",
    )
    return {"assigned_count": assigned_count, "validation": new_validation}


def update_roster_entry(
    roster_date: str, employee_id: int, new_status: str, notes: str = "Manual edit"
) -> dict:
    """Manually change one employee's status on one date and re-validate that month."""
    execute_write(
        """
        INSERT INTO roster_entries (roster_date, employee_id, status, is_manual_override, notes)
        VALUES (?, ?, ?, 1, ?)
        ON CONFLICT(roster_date, employee_id) DO UPDATE SET
            status = excluded.status,
            is_manual_override = 1,
            notes = excluded.notes;
        """,
        (roster_date, employee_id, new_status, notes),
    )
    d = date.fromisoformat(roster_date)
    emp_name = query_all("SELECT name FROM employees WHERE id = ?;", (employee_id,))[0]["name"]
    approval = get_roster_approval_status(d.year, d.month)
    is_pub = approval["status"] == "PUBLISHED"
    pod_lead = _get_pod_lead_for_employee(employee_id)

    log_change_event(
        d.year,
        d.month,
        "PUBLISHED_CHANGE_ALERT" if is_pub else "MANUAL_EDIT",
        f"{emp_name} changed to {new_status} on {roster_date} ({notes}).",
        notify_targets=f"{emp_name}, {pod_lead} (Published Roster Alert)" if is_pub else "Operations Manager",
    )
    return validate_month_roster(d.year, d.month)


def record_unavailability_and_update(
    employee_id: int,
    target_date: str,
    leave_type: str = "UNAVAILABLE",
    notes: str = "Reported unavailable",
) -> dict:
    """
    Record an employee leave/unavailability, update that date without rebuilding the whole month,
    log a notification alert if the roster is already published, and return live impact analysis.
    """
    execute_write(
        """
        INSERT INTO employee_leaves (employee_id, leave_date, leave_type, status, notes)
        VALUES (?, ?, ?, 'APPROVED', ?)
        ON CONFLICT(employee_id, leave_date) DO UPDATE SET
            leave_type = excluded.leave_type,
            status = 'APPROVED',
            notes = excluded.notes;
        """,
        (employee_id, target_date, leave_type, notes),
    )
    execute_write(
        """
        INSERT INTO roster_entries (roster_date, employee_id, status, is_manual_override, notes)
        VALUES (?, ?, ?, 1, ?)
        ON CONFLICT(roster_date, employee_id) DO UPDATE SET
            status = excluded.status,
            is_manual_override = 1,
            notes = excluded.notes;
        """,
        (target_date, employee_id, leave_type, notes),
    )

    impact = simulate_unavailability_impact(employee_id, target_date)
    d = date.fromisoformat(target_date)
    approval = get_roster_approval_status(d.year, d.month)
    is_pub = approval["status"] == "PUBLISHED"
    emp_name = impact["employee"]["name"] if impact["employee"] else f"Emp #{employee_id}"
    pod_lead = _get_pod_lead_for_employee(employee_id)
    gap_brands = [i["brand_name"] for i in impact["impacts"] if i["outcome"] in ("GAP_CREATED", "UNDERSTAFFED")]
    gap_note = f" Gaps created: {', '.join(gap_brands)}." if gap_brands else " Covered by remaining teammates."

    log_change_event(
        d.year,
        d.month,
        "PUBLISHED_CHANGE_ALERT" if is_pub else "UNAVAILABILITY_RECORDED",
        f"{emp_name} marked {leave_type} on {target_date}.{gap_note}",
        notify_targets=f"{pod_lead}, {emp_name} (Immediate Notification)" if is_pub else pod_lead,
    )

    validation = validate_month_roster(d.year, d.month)
    return {"impact": impact, "validation": validation}


def assign_temporary_cover(
    cover_date: str,
    brand_id: int,
    process_id: int,
    employee_id: int,
    notes: str = "Assigned backup cover",
) -> dict:
    """Assign a temporary 1-day backup employee for a brand + process and re-validate."""
    execute_write(
        """
        INSERT OR REPLACE INTO temporary_covers
        (cover_date, brand_id, process_id, employee_id, notes)
        VALUES (?, ?, ?, ?, ?);
        """,
        (cover_date, brand_id, process_id, employee_id, notes),
    )
    d = date.fromisoformat(cover_date)
    emp_name = query_all("SELECT name FROM employees WHERE id = ?;", (employee_id,))[0]["name"]
    brand_name = query_all("SELECT name FROM brands WHERE id = ?;", (brand_id,))[0]["name"]
    proc_code = query_all("SELECT code FROM processes WHERE id = ?;", (process_id,))[0]["code"]
    pod_lead = _get_pod_lead_for_employee(employee_id)

    log_change_event(
        d.year,
        d.month,
        "BACKUP_ASSIGNED",
        f"{emp_name} assigned as backup for {brand_name} ({proc_code}) on {cover_date}.",
        notify_targets=f"{emp_name}, {pod_lead}",
    )
    return validate_month_roster(d.year, d.month)


def remove_temporary_cover(cover_id: int, year: int, month: int) -> dict:
    """Remove a temporary backup cover and re-validate the month."""
    execute_write("DELETE FROM temporary_covers WHERE id = ?;", (cover_id,))
    log_change_event(
        year,
        month,
        "BACKUP_REMOVED",
        f"Removed temporary backup cover #{cover_id}.",
        notify_targets="Operations Manager",
    )
    return validate_month_roster(year, month)


if __name__ == "__main__":
    from db import init_db

    init_db()
    plans = compare_roster_plans(2026, 12)
    print("Plan Comparison (December 2026):")
    for key in ("plan_a", "plan_b"):
        p = plans[key]
        print(
            f"  - {p['title']}: Coverage {p['coverage_pct']}% | "
            f"Critical Gaps: {p['total_critical_gaps']} | "
            f"Preference Overrides: {p['preference_overrides']}"
        )