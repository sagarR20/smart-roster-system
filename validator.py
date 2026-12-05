import calendar
from collections import defaultdict
from datetime import date

from db import query_all

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def get_month_dates(year: int, month: int) -> list[date]:
    """Return every calendar date in the given year and month."""
    num_days = calendar.monthrange(year, month)[1]
    return [date(year, month, d) for d in range(1, num_days + 1)]


def get_holidays_map() -> dict[str, str]:
    """Return a dict mapping 'YYYY-MM-DD' -> holiday name."""
    rows = query_all("SELECT holiday_date, name FROM public_holidays;")
    return {row["holiday_date"]: row["name"] for row in rows}


def required_staff_for_rule(rule: dict, day: date, holidays_map: dict[str, str]) -> int:
    """
    Calculate how many employees a brand + process requires on a specific date.
    This strictly separates a brand's operating calendar from individual employee schedules.
    """
    date_str = day.isoformat()
    is_sunday = day.weekday() == 6  # Python weekday(): 0=Mon ... 6=Sun
    is_holiday = date_str in holidays_map
    cal_type = rule["calendar_type"]

    if cal_type == "SUN_HOLIDAYS_OFF":
        if is_sunday or is_holiday:
            return 0
        return rule["min_staff_weekday"]

    if cal_type == "DAILY_EX_HOLIDAYS":
        if is_holiday:
            return 0
        return rule["min_staff_sunday"] if is_sunday else rule["min_staff_weekday"]

    # cal_type == "365_DAYS"
    return rule["min_staff_sunday"] if is_sunday else rule["min_staff_weekday"]


def validate_month_roster(year: int, month: int) -> dict:
    """
    Validate an entire month's saved roster against all hard constraints and soft preferences.
    Returns a summary, a full list of conflicts, and daily brand-process coverage details.
    """
    dates = get_month_dates(year, month)
    start_str = dates[0].isoformat()
    end_str = dates[-1].isoformat()
    holidays_map = get_holidays_map()

    # Fetch core data from SQLite
    employees = query_all(
        """
        SELECT e.*, p.name AS pod_name
        FROM employees e
        JOIN pods p ON e.pod_id = p.id
        WHERE e.is_active = 1
        ORDER BY e.pod_id, e.role DESC, e.name;
        """
    )
    emp_by_id = {e["id"]: e for e in employees}

    roster_rows = query_all(
        """
        SELECT * FROM roster_entries
        WHERE roster_date BETWEEN ? AND ?;
        """,
        (start_str, end_str),
    )

    if not roster_rows:
        return {
            "has_roster": False,
            "summary": {
                "critical_count": 0,
                "warning_count": 0,
                "total_required_slots": 0,
                "covered_slots": 0,
                "coverage_pct": 0.0,
            },
            "conflicts": [],
            "daily_coverage": [],
        }

    # Map (date_str, employee_id) -> status
    roster_map = {(r["roster_date"], r["employee_id"]): r["status"] for r in roster_rows}

    rules = query_all(
        """
        SELECT r.*, b.name AS brand_name, b.pod_id, pod.name AS pod_name,
               pr.code AS process_code, pr.name AS process_name
        FROM brand_process_rules r
        JOIN brands b ON r.brand_id = b.id
        JOIN pods pod ON b.pod_id = pod.id
        JOIN processes pr ON r.process_id = pr.id
        ORDER BY b.name, pr.code;
        """
    )

    assignments = query_all("SELECT * FROM assignments;")
    # Map (brand_id, process_id) -> list of assigned employee_ids
    assigned_by_bp = defaultdict(list)
    # Map employee_id -> set of brand_ids they regularly handle
    brands_by_emp = defaultdict(set)
    for a in assignments:
        assigned_by_bp[(a["brand_id"], a["process_id"])].append(a["employee_id"])
        brands_by_emp[a["employee_id"]].add(a["brand_id"])

    temp_covers = query_all(
        """
        SELECT tc.*, b.name AS brand_name, pr.code AS process_code
        FROM temporary_covers tc
        JOIN brands b ON tc.brand_id = b.id
        JOIN processes pr ON tc.process_id = pr.id
        WHERE tc.cover_date BETWEEN ? AND ?;
        """,
        (start_str, end_str),
    )
    covers_by_day_bp = defaultdict(list)
    cover_brands_by_day_emp = defaultdict(set)
    for tc in temp_covers:
        covers_by_day_bp[(tc["cover_date"], tc["brand_id"], tc["process_id"])].append(tc)
        cover_brands_by_day_emp[(tc["cover_date"], tc["employee_id"])].add(tc["brand_id"])

    leaves = query_all(
        """
        SELECT * FROM employee_leaves
        WHERE leave_date BETWEEN ? AND ? AND status = 'APPROVED';
        """,
        (start_str, end_str),
    )
    leave_map = {(lv["leave_date"], lv["employee_id"]): lv for lv in leaves}

    conflicts = []
    daily_coverage = []
    total_required_slots = 0
    covered_slots = 0

    # -------------------------------------------------------------------------
    # CHECK 1: Brand + Process Daily Coverage (Gaps & Understaffing)
    # -------------------------------------------------------------------------
    for day in dates:
        date_str = day.isoformat()
        for rule in rules:
            req = required_staff_for_rule(rule, day, holidays_map)
            bp_key = (rule["brand_id"], rule["process_id"])
            assigned_ids = assigned_by_bp.get(bp_key, [])

            working_primary = [
                eid for eid in assigned_ids if roster_map.get((date_str, eid)) == "WORKING"
            ]

            # Include valid temporary backup covers who are actually WORKING today
            working_covers = []
            for tc in covers_by_day_bp.get((date_str, rule["brand_id"], rule["process_id"]), []):
                cid = tc["employee_id"]
                if roster_map.get((date_str, cid)) == "WORKING":
                    if cid not in working_primary:
                        working_covers.append(cid)
                else:
                    emp_name = emp_by_id.get(cid, {}).get("name", f"Emp #{cid}")
                    conflicts.append(
                        {
                            "severity": "CRITICAL",
                            "category": "INVALID_COVER",
                            "date": date_str,
                            "pod_name": rule["pod_name"],
                            "brand_id": rule["brand_id"],
                            "brand_name": rule["brand_name"],
                            "process_id": rule["process_id"],
                            "process_code": rule["process_code"],
                            "employee_id": cid,
                            "employee_name": emp_name,
                            "required": req,
                            "actual": len(working_primary),
                            "message": (
                                f"{emp_name} is assigned as backup for {rule['brand_name']} "
                                f"({rule['process_code']}), but their roster status is "
                                f"{roster_map.get((date_str, cid), 'UNSCHEDULED')}."
                            ),
                        }
                    )

            total_working = len(working_primary) + len(working_covers)

            if req == 0:
                cov_status = "NOT_REQUIRED"
            else:
                total_required_slots += 1
                if total_working >= req:
                    cov_status = "COVERED"
                    covered_slots += 1
                elif total_working == 0:
                    cov_status = "GAP"
                    reasons = []
                    for eid in assigned_ids:
                        st = roster_map.get((date_str, eid), "UNSCHEDULED")
                        ename = emp_by_id.get(eid, {}).get("name", f"Emp #{eid}")
                        reasons.append(f"{ename} ({st})")
                    reason_text = ", ".join(reasons) if reasons else "No employees assigned"
                    conflicts.append(
                        {
                            "severity": "CRITICAL",
                            "category": "COVERAGE_GAP",
                            "date": date_str,
                            "pod_name": rule["pod_name"],
                            "brand_id": rule["brand_id"],
                            "brand_name": rule["brand_name"],
                            "process_id": rule["process_id"],
                            "process_code": rule["process_code"],
                            "employee_id": assigned_ids[0] if len(assigned_ids) == 1 else None,
                            "employee_name": (
                                emp_by_id[assigned_ids[0]]["name"]
                                if len(assigned_ids) == 1 and assigned_ids[0] in emp_by_id
                                else "Multiple / Unassigned"
                            ),
                            "required": req,
                            "actual": 0,
                            "message": (
                                f"{rule['brand_name']} ({rule['process_code']}) needs {req} staff on "
                                f"{date_str} ({DAY_NAMES[day.weekday()]}) but has 0 working. "
                                f"Assigned status: {reason_text}."
                            ),
                        }
                    )
                else:
                    cov_status = "UNDERSTAFFED"
                    conflicts.append(
                        {
                            "severity": "CRITICAL",
                            "category": "UNDERSTAFFED",
                            "date": date_str,
                            "pod_name": rule["pod_name"],
                            "brand_id": rule["brand_id"],
                            "brand_name": rule["brand_name"],
                            "process_id": rule["process_id"],
                            "process_code": rule["process_code"],
                            "employee_id": None,
                            "employee_name": "Shared Team",
                            "required": req,
                            "actual": total_working,
                            "message": (
                                f"{rule['brand_name']} ({rule['process_code']}) needs {req} staff on "
                                f"{date_str}, but only {total_working} working."
                            ),
                        }
                    )

            daily_coverage.append(
                {
                    "date": date_str,
                    "pod_id": rule["pod_id"],
                    "pod_name": rule["pod_name"],
                    "brand_id": rule["brand_id"],
                    "brand_name": rule["brand_name"],
                    "process_id": rule["process_id"],
                    "process_code": rule["process_code"],
                    "calendar_type": rule["calendar_type"],
                    "required": req,
                    "actual": total_working,
                    "working_names": [emp_by_id[i]["name"] for i in working_primary if i in emp_by_id],
                    "cover_names": [emp_by_id[i]["name"] for i in working_covers if i in emp_by_id],
                    "status": cov_status,
                }
            )

    # -------------------------------------------------------------------------
    # CHECK 2: Employee-Level Constraints (Leaves, Overwork, Preferences, Load)
    # -------------------------------------------------------------------------
    for emp in employees:
        eid = emp["id"]
        weekly_work_days = defaultdict(list)

        for day in dates:
            date_str = day.isoformat()
            status = roster_map.get((date_str, eid))

            # 2a. Approved leave conflict (CRITICAL)
            if (date_str, eid) in leave_map and status == "WORKING":
                lv = leave_map[(date_str, eid)]
                conflicts.append(
                    {
                        "severity": "CRITICAL",
                        "category": "LEAVE_CONFLICT",
                        "date": date_str,
                        "pod_name": emp["pod_name"],
                        "brand_id": None,
                        "brand_name": "—",
                        "process_id": None,
                        "process_code": "—",
                        "employee_id": eid,
                        "employee_name": emp["name"],
                        "required": 0,
                        "actual": 1,
                        "message": (
                            f"{emp['name']} is marked WORKING on {date_str}, conflicting with "
                            f"approved {lv['leave_type']} ({lv['notes'] or 'no note'})."
                        ),
                    }
                )

            if status == "WORKING":
                iso_week = day.isocalendar()[:2]
                weekly_work_days[iso_week].append(date_str)

                # 2b. Soft preference violation (WARNING): working on preferred weekly-off day
                if day.weekday() == emp["preferred_weekly_off"]:
                    conflicts.append(
                        {
                            "severity": "WARNING",
                            "category": "PREFERENCE_VIOLATION",
                            "date": date_str,
                            "pod_name": emp["pod_name"],
                            "brand_id": None,
                            "brand_name": "—",
                            "process_id": None,
                            "process_code": "—",
                            "employee_id": eid,
                            "employee_name": emp["name"],
                            "required": 1,
                            "actual": 1,
                            "message": (
                                f"{emp['name']} is working on preferred off day "
                                f"({DAY_NAMES[emp['preferred_weekly_off']]}) on {date_str} "
                                f"to prioritize client coverage."
                            ),
                        }
                    )

                # 2c. High workload check (WARNING): covering >= 3 brands simultaneously
                active_brands = brands_by_emp.get(eid, set()) | cover_brands_by_day_emp.get(
                    (date_str, eid), set()
                )
                if len(active_brands) >= 3:
                    conflicts.append(
                        {
                            "severity": "WARNING",
                            "category": "HIGH_WORKLOAD",
                            "date": date_str,
                            "pod_name": emp["pod_name"],
                            "brand_id": None,
                            "brand_name": f"{len(active_brands)} brands",
                            "process_id": None,
                            "process_code": "MULTI",
                            "employee_id": eid,
                            "employee_name": emp["name"],
                            "required": 1,
                            "actual": len(active_brands),
                            "message": (
                                f"{emp['name']} is covering {len(active_brands)} brands on {date_str}. "
                                f"Verify bandwidth."
                            ),
                        }
                    )

        # 2d. Weekly overwork check (CRITICAL)
        for (iso_year, iso_wk), worked_dates in weekly_work_days.items():
            if len(worked_dates) > emp["max_days_per_week"]:
                conflicts.append(
                    {
                        "severity": "CRITICAL",
                        "category": "OVERWORK_VIOLATION",
                        "date": worked_dates[-1],
                        "pod_name": emp["pod_name"],
                        "brand_id": None,
                        "brand_name": "—",
                        "process_id": None,
                        "process_code": "—",
                        "employee_id": eid,
                        "employee_name": emp["name"],
                        "required": emp["max_days_per_week"],
                        "actual": len(worked_dates),
                        "message": (
                            f"{emp['name']} is scheduled for {len(worked_dates)} days in week "
                            f"{iso_year}-W{iso_wk:02d} (max allowed: {emp['max_days_per_week']})."
                        ),
                    }
                )

    critical_count = sum(1 for c in conflicts if c["severity"] == "CRITICAL")
    warning_count = sum(1 for c in conflicts if c["severity"] == "WARNING")
    coverage_pct = (
        round((covered_slots / total_required_slots) * 100, 1)
        if total_required_slots > 0
        else 100.0
    )

    return {
        "has_roster": True,
        "summary": {
            "critical_count": critical_count,
            "warning_count": warning_count,
            "total_required_slots": total_required_slots,
            "covered_slots": covered_slots,
            "coverage_pct": coverage_pct,
        },
        "conflicts": conflicts,
        "daily_coverage": daily_coverage,
    }


def suggest_backups(brand_id: int, process_id: int, target_date: str, limit: int = 5) -> list[dict]:
    """
    Recommend the best available backup employees to cover a brand + process on target_date.
    Prioritizes: working today -> same pod -> Pod Lead or same process skill -> lowest brand load.
    """
    brand_rows = query_all("SELECT * FROM brands WHERE id = ?", (brand_id,))
    if not brand_rows:
        return []
    brand = brand_rows[0]

    # Employees already permanently assigned to this exact brand + process
    already_assigned = {
        r["employee_id"]
        for r in query_all(
            "SELECT employee_id FROM assignments WHERE brand_id = ? AND process_id = ?",
            (brand_id, process_id),
        )
    }

    # Employees who are WORKING on target_date
    working_emps = query_all(
        """
        SELECT e.id, e.name, e.role, e.pod_id, p.name AS pod_name
        FROM roster_entries r
        JOIN employees e ON r.employee_id = e.id
        JOIN pods p ON e.pod_id = p.id
        WHERE r.roster_date = ? AND r.status = 'WORKING' AND e.is_active = 1;
        """,
        (target_date,),
    )

    # Which processes each employee handles & how many brands they manage
    emp_processes = defaultdict(set)
    emp_brand_count = defaultdict(set)
    for a in query_all("SELECT employee_id, brand_id, process_id FROM assignments;"):
        emp_processes[a["employee_id"]].add(a["process_id"])
        emp_brand_count[a["employee_id"]].add(a["brand_id"])

    # Also count any temporary covers already assigned on target_date
    for tc in query_all(
        "SELECT employee_id, brand_id FROM temporary_covers WHERE cover_date = ?",
        (target_date,),
    ):
        emp_brand_count[tc["employee_id"]].add(tc["brand_id"])

    candidates = []
    for emp in working_emps:
        eid = emp["id"]
        if eid in already_assigned:
            continue

        same_pod = emp["pod_id"] == brand["pod_id"]
        same_process = process_id in emp_processes[eid]
        is_pod_lead = emp["role"] == "Pod Lead"
        brand_load = len(emp_brand_count[eid])

        # Simple, transparent scoring rule (higher = better backup fit)
        score = 0
        reasons = []
        if same_pod:
            score += 40
            reasons.append("Same Pod")
        if is_pod_lead and same_pod:
            score += 35
            reasons.append("Pod Lead escalation cover")
        if same_process:
            score += 25
            reasons.append("Trained on same process")
        score -= brand_load * 10
        reasons.append(f"Current load: {brand_load} brand(s)")

        candidates.append(
            {
                "employee_id": eid,
                "name": emp["name"],
                "role": emp["role"],
                "pod_name": emp["pod_name"],
                "brand_load": brand_load,
                "score": score,
                "reason": " | ".join(reasons),
            }
        )

    candidates.sort(key=lambda c: (-c["score"], c["brand_load"], c["name"]))
    return candidates[:limit]


def simulate_unavailability_impact(employee_id: int, target_date: str) -> dict:
    """
    Evaluate what happens if employee_id is unavailable on target_date:
    - Shows every brand + process the employee handles
    - Checks whether remaining teammates can still satisfy required coverage
    - Suggests backup candidates for any resulting gap
    """
    day = date.fromisoformat(target_date)
    holidays_map = get_holidays_map()

    emp_rows = query_all(
        """
        SELECT e.*, p.name AS pod_name
        FROM employees e JOIN pods p ON e.pod_id = p.id
        WHERE e.id = ?;
        """,
        (employee_id,),
    )
    if not emp_rows:
        return {"employee": None, "impacts": []}
    emp = emp_rows[0]

    # All brand + process pairs assigned to this employee
    emp_assignments = query_all(
        """
        SELECT a.brand_id, a.process_id, b.name AS brand_name,
               pr.code AS process_code, r.calendar_type,
               r.min_staff_weekday, r.min_staff_sunday
        FROM assignments a
        JOIN brands b ON a.brand_id = b.id
        JOIN processes pr ON a.process_id = pr.id
        JOIN brand_process_rules r
          ON r.brand_id = a.brand_id AND r.process_id = a.process_id
        WHERE a.employee_id = ?
        ORDER BY b.name, pr.code;
        """,
        (employee_id,),
    )

    impacts = []
    for item in emp_assignments:
        req = required_staff_for_rule(item, day, holidays_map)

        # Find OTHER employees assigned to the same brand + process who are WORKING on target_date
        other_working = query_all(
            """
            SELECT e.id, e.name
            FROM assignments a
            JOIN employees e ON a.employee_id = e.id
            JOIN roster_entries re
              ON re.employee_id = e.id AND re.roster_date = ?
            WHERE a.brand_id = ? AND a.process_id = ?
              AND a.employee_id != ? AND re.status = 'WORKING';
            """,
            (target_date, item["brand_id"], item["process_id"], employee_id),
        )

        # Also check existing temporary covers on target_date
        active_covers = query_all(
            """
            SELECT e.id, e.name
            FROM temporary_covers tc
            JOIN employees e ON tc.employee_id = e.id
            JOIN roster_entries re
              ON re.employee_id = e.id AND re.roster_date = ?
            WHERE tc.cover_date = ? AND tc.brand_id = ? AND tc.process_id = ?
              AND tc.employee_id != ? AND re.status = 'WORKING';
            """,
            (target_date, target_date, item["brand_id"], item["process_id"], employee_id),
        )

        remaining_names = list({r["name"] for r in other_working + active_covers})
        remaining_count = len(remaining_names)

        if req == 0:
            outcome = "NO_IMPACT_CLOSED"
            detail = "Brand/process does not operate on this date."
            backups = []
        elif remaining_count >= req:
            outcome = "COVERED_BY_TEAM"
            detail = f"Still covered ({remaining_count}/{req}) by: {', '.join(remaining_names)}."
            backups = []
        else:
            outcome = "GAP_CREATED" if remaining_count == 0 else "UNDERSTAFFED"
            detail = (
                f"Needs {req} staff, only {remaining_count} remaining. "
                f"Backup required."
            )
            backups = suggest_backups(item["brand_id"], item["process_id"], target_date, limit=3)

        impacts.append(
            {
                "brand_id": item["brand_id"],
                "brand_name": item["brand_name"],
                "process_id": item["process_id"],
                "process_code": item["process_code"],
                "required": req,
                "remaining_working": remaining_count,
                "remaining_names": remaining_names,
                "outcome": outcome,
                "detail": detail,
                "recommended_backups": backups,
            }
        )

    return {"employee": emp, "date": target_date, "impacts": impacts}


if __name__ == "__main__":
    # Quick sanity check of calendar rules on 3 different day types
    holidays = get_holidays_map()
    sample_rules = query_all(
        """
        SELECT r.*, b.name AS brand_name, pr.code AS process_code
        FROM brand_process_rules r
        JOIN brands b ON r.brand_id = b.id
        JOIN processes pr ON r.process_id = pr.id
        WHERE b.name IN ('GlowBotanics', 'DermaLeaf', 'UrbanThread D2C')
        ORDER BY b.name, pr.code;
        """
    )

    test_days = [
        date(2026, 12, 10),  # Regular Thursday
        date(2026, 12, 13),  # Sunday
        date(2026, 12, 25),  # Christmas (Public Holiday)
    ]

    print("Testing brand operating calendar rules:")
    for d in test_days:
        label = holidays.get(d.isoformat(), DAY_NAMES[d.weekday()])
        print(f"\nDate: {d.isoformat()} ({label})")
        for r in sample_rules:
            req = required_staff_for_rule(r, d, holidays)
            print(
                f"  - {r['brand_name']:16s} | {r['process_code']:3s} "
                f"| {r['calendar_type']:17s} -> Required staff: {req}"
            )