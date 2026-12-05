import calendar
import os
import sqlite3
from datetime import date

import pandas as pd
import streamlit as st

from ai_assistant import generate_ops_brief
from db import execute_write, init_db, query_all
from scheduler import (
    assign_temporary_cover,
    auto_fill_backup_covers,
    compare_roster_plans,
    generate_monthly_roster,
    get_change_logs,
    get_roster_approval_status,
    record_unavailability_and_update,
    remove_temporary_cover,
    set_roster_approval_status,
    update_roster_entry,
)
from seed_data import seed_database
from ui_styles import (
    build_daily_coverage_chart,
    build_pod_coverage_chart,
    inject_custom_css,
    render_kpi_card,
)
from validator import (
    DAY_NAMES,
    get_holidays_map,
    get_month_dates,
    simulate_unavailability_impact,
    suggest_backups,
    validate_month_roster,
)

# -----------------------------------------------------------------------------
# Page Config, Theme Injection & Display Constants
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="Smart Roster Management System",
    page_icon="📅",
    layout="wide",
)
inject_custom_css()

STATUS_SHORT = {
    "WORKING": "W",
    "WEEKLY_OFF": "WO",
    "PUBLIC_HOLIDAY": "PH",
    "PLANNED_LEAVE": "PL",
    "COMP_OFF": "CO",
    "UNAVAILABLE": "UA",
}

STATUS_OPTIONS = list(STATUS_SHORT.keys())

CALENDAR_LABELS = {
    "365_DAYS": "365 Days (All Days Open)",
    "DAILY_EX_HOLIDAYS": "Daily Except Public Holidays",
    "SUN_HOLIDAYS_OFF": "Sundays & Public Holidays Off",
}

STRATEGY_LABELS = {
    "coverage_first": "Coverage-First (Protect Client SLAs)",
    "preference_first": "Preference-First (Honor Off Days)",
}


def bootstrap_if_needed() -> None:
    """Ensure tables exist and seed sample data on first run (critical for cloud deployment)."""
    init_db()
    if not query_all("SELECT id FROM pods LIMIT 1;"):
        seed_database()
        generate_monthly_roster(2026, 12, strategy="coverage_first")


def style_roster_cell(val: str) -> str:
    """Apply clean, readable color coding to compact roster status codes."""
    colors = {
        "W": "background-color: #DCFCE7; color: #166534; font-weight: 600;",
        "WO": "background-color: #F1F5F9; color: #475569;",
        "PH": "background-color: #DBEAFE; color: #1E40AF; font-weight: 600;",
        "PL": "background-color: #FEF3C7; color: #92400E; font-weight: 600;",
        "CO": "background-color: #EDE9FE; color: #5B21B6; font-weight: 600;",
        "UA": "background-color: #FEE2E2; color: #991B1B; font-weight: 700;",
    }
    return colors.get(val, "")


def style_coverage_cell(val: str) -> str:
    """Color code daily brand/process coverage cells."""
    if not isinstance(val, str):
        return ""
    if val.startswith("GAP"):
        return "background-color: #FEE2E2; color: #991B1B; font-weight: 700;"
    if val.startswith("LOW"):
        return "background-color: #FEF3C7; color: #92400E; font-weight: 700;"
    if val.startswith("OK"):
        return "background-color: #DCFCE7; color: #166534;"
    if val == "OFF":
        return "background-color: #F8FAFC; color: #94A3B8;"
    return ""


def build_employee_grid(
    year: int, month: int, pod_id: int | None = None, employee_ids: list[int] | None = None
) -> pd.DataFrame:
    """Build a compact Employee x Day-of-Month DataFrame for stakeholder roster views."""
    dates = get_month_dates(year, month)
    start_str, end_str = dates[0].isoformat(), dates[-1].isoformat()

    sql = """
        SELECT e.id, e.name, e.role, p.name AS pod_name
        FROM employees e
        JOIN pods p ON e.pod_id = p.id
        WHERE e.is_active = 1
    """
    params = []
    if pod_id is not None:
        sql += " AND e.pod_id = ?"
        params.append(pod_id)
    sql += " ORDER BY e.pod_id, e.role DESC, e.name;"
    emps = query_all(sql, tuple(params))

    if employee_ids is not None:
        id_set = set(employee_ids)
        emps = [e for e in emps if e["id"] in id_set]

    roster_rows = query_all(
        "SELECT roster_date, employee_id, status FROM roster_entries WHERE roster_date BETWEEN ? AND ?;",
        (start_str, end_str),
    )
    roster_map = {(r["roster_date"], r["employee_id"]): r["status"] for r in roster_rows}

    records = []
    for emp in emps:
        row = {
            "Employee": emp["name"],
            "Role": emp["role"],
            "Pod": emp["pod_name"].split(" (")[0],
        }
        for d in dates:
            col_label = f"{d.day:02d} {DAY_NAMES[d.weekday()][:2]}"
            full_status = roster_map.get((d.isoformat(), emp["id"]), "")
            row[col_label] = STATUS_SHORT.get(full_status, "-")
        records.append(row)

    return pd.DataFrame(records)


bootstrap_if_needed()

# -----------------------------------------------------------------------------
# Sidebar Navigation & Controls
# -----------------------------------------------------------------------------
st.sidebar.markdown("### Roster Controls")

month_names = [calendar.month_name[m] for m in range(1, 13)]
selected_year = st.sidebar.selectbox("Year", [2026, 2027], index=0)
default_month_idx = 11 if selected_year == 2026 else 0  # Dec 2026 or Jan 2027
selected_month_name = st.sidebar.selectbox("Month", month_names, index=default_month_idx)
selected_month = month_names.index(selected_month_name) + 1

selected_strategy = st.sidebar.selectbox(
    "Scheduling Strategy",
    list(STRATEGY_LABELS.keys()),
    format_func=lambda k: STRATEGY_LABELS[k],
)
preserve_edits = st.sidebar.checkbox("Keep manual overrides on regenerate", value=True)

if st.sidebar.button("Generate / Regenerate Roster", type="primary"):
    generate_monthly_roster(
        selected_year,
        selected_month,
        preserve_manual_overrides=preserve_edits,
        strategy=selected_strategy,
    )
    st.sidebar.success(f"Generated {selected_month_name} {selected_year} roster.")
    st.rerun()

# Approval Workflow Controls
st.sidebar.divider()
st.sidebar.markdown("### Approval Workflow")
approval = get_roster_approval_status(selected_year, selected_month)
is_published = approval["status"] == "PUBLISHED"
st.sidebar.caption(
    f"Status: **{approval['status']}**  \n"
    f"Last updated: {approval['updated_at']}"
)
if not is_published:
    if st.sidebar.button("Publish Roster to Pods"):
        set_roster_approval_status(selected_year, selected_month, "PUBLISHED")
        st.sidebar.success("Roster published! Future edits will log stakeholder alerts.")
        st.rerun()
else:
    if st.sidebar.button("Revert Roster to Draft"):
        set_roster_approval_status(selected_year, selected_month, "DRAFT")
        st.sidebar.info("Roster reverted to Draft mode.")
        st.rerun()

# Database Snapshot & Reset
st.sidebar.divider()
st.sidebar.markdown("### Workspace Data")
emp_count = query_all("SELECT COUNT(*) AS c FROM employees WHERE is_active = 1;")[0]["c"]
brand_count = query_all("SELECT COUNT(*) AS c FROM brands;")[0]["c"]
pod_count = query_all("SELECT COUNT(*) AS c FROM pods;")[0]["c"]
st.sidebar.caption(f"Pods: **{pod_count}** | Staff: **{emp_count}** | Brands: **{brand_count}**")

if st.sidebar.button("Reset to Sample Dataset"):
    seed_database()
    generate_monthly_roster(selected_year, selected_month, strategy="coverage_first")
    st.sidebar.info("Sample dataset restored.")
    st.rerun()

# -----------------------------------------------------------------------------
# Hero Header Banner
# -----------------------------------------------------------------------------
badge_class = "badge-published" if is_published else "badge-draft"
badge_text = "PUBLISHED ROSTER" if is_published else "DRAFT MODE"

st.markdown(
    f"""
    <div class="hero-header">
        <div>
            <div class="hero-title">Smart Roster Management System</div>
            <div class="hero-subtitle">
                Multi-Brand D2C Operations Planner &mdash; <b>{selected_month_name} {selected_year}</b>
                &nbsp;|&nbsp; {pod_count} Pods &middot; {emp_count} Employees &middot; {brand_count} Brands
            </div>
        </div>
        <div>
            <span class="status-badge {badge_class}">{badge_text}</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

validation = validate_month_roster(selected_year, selected_month)

if not validation["has_roster"]:
    st.warning(
        f"No roster exists yet for **{selected_month_name} {selected_year}**. "
        f"Generate one below or from the sidebar."
    )
    if st.button(f"Generate {selected_month_name} {selected_year} Roster Now", type="primary"):
        generate_monthly_roster(selected_year, selected_month, strategy=selected_strategy)
        st.rerun()
    st.stop()

summary = validation["summary"]
month_dates = get_month_dates(selected_year, selected_month)
start_str, end_str = month_dates[0].isoformat(), month_dates[-1].isoformat()

active_covers = query_all(
    """
    SELECT tc.id, tc.cover_date, b.name AS brand_name, pr.code AS process_code,
           e.name AS employee_name, tc.notes
    FROM temporary_covers tc
    JOIN brands b ON tc.brand_id = b.id
    JOIN processes pr ON tc.process_id = pr.id
    JOIN employees e ON tc.employee_id = e.id
    WHERE tc.cover_date BETWEEN ? AND ?
    ORDER BY tc.cover_date, b.name;
    """,
    (start_str, end_str),
)

# -----------------------------------------------------------------------------
# Top SaaS KPI Cards
# -----------------------------------------------------------------------------
cov_color = "#10B981" if summary["coverage_pct"] >= 99 else ("#F59E0B" if summary["coverage_pct"] >= 95 else "#EF4444")
crit_color = "#10B981" if summary["critical_count"] == 0 else "#EF4444"

k1, k2, k3, k4 = st.columns(4)
with k1:
    render_kpi_card(
        "Required Coverage Met",
        f"{summary['coverage_pct']}%",
        f"{summary['covered_slots']} of {summary['total_required_slots']} required slots",
        accent_color=cov_color,
    )
with k2:
    render_kpi_card(
        "Critical Conflicts",
        str(summary["critical_count"]),
        "All hard constraints met" if summary["critical_count"] == 0 else "Coverage gaps / hard violations",
        accent_color=crit_color,
    )
with k3:
    render_kpi_card(
        "Soft Warnings",
        str(summary["warning_count"]),
        "Preferred-off overrides & high load",
        accent_color="#F59E0B",
    )
with k4:
    render_kpi_card(
        "Active Backup Covers",
        str(len(active_covers)),
        "1-day temporary gap covers assigned",
        accent_color="#4F46E5",
    )

st.markdown("<div style='height: 0.75rem;'></div>", unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# Main 5 Tabs
# -----------------------------------------------------------------------------
tab_overview, tab_views, tab_conflicts, tab_changes, tab_config = st.tabs(
    [
        "Overview & AI Copilot",
        "Roster Views",
        "Conflicts & Plan Compare",
        "Handle Changes & Audit Log",
        "Team, Brands & Rules",
    ]
)

# =============================================================================
# TAB 1: EXECUTIVE OVERVIEW, CHARTS & AI OPERATIONS COPILOT
# =============================================================================
with tab_overview:
    ch1, ch2 = st.columns([1.45, 1])
    with ch1:
        st.plotly_chart(build_daily_coverage_chart(validation["daily_coverage"]))
    with ch2:
        st.plotly_chart(build_pod_coverage_chart(validation["daily_coverage"]))

    st.subheader("AI Operations Copilot Briefing")
    has_llm_key = bool(os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"))
    use_llm = st.toggle(
        "Use optional LLM narrative (requires LLM_API_KEY in .env)",
        value=False,
        disabled=not has_llm_key,
        help="Runs deterministically by default so the app never fails without an API key.",
    )

    brief = generate_ops_brief(selected_year, selected_month, validation, use_llm=use_llm)

    st.markdown(
        f"""
        <div class="copilot-box">
            <div style="font-size:0.78rem; font-weight:700; color:#4F46E5; text-transform:uppercase; letter-spacing:0.04em;">
                {brief['mode']}
            </div>
            <div style="font-size:1.05rem; font-weight:600; color:#0F172A; margin-top:0.25rem;">
                {brief['headline']}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if brief["llm_narrative"]:
        st.info(brief["llm_narrative"])

    b_col1, b_col2 = st.columns(2)
    with b_col1:
        st.markdown("**Root Cause Breakdown**")
        for item in brief["root_causes"]:
            st.markdown(f"- {item}")
        if brief["hotspots"]:
            st.markdown("**Risk Hotspots**")
            for hs in brief["hotspots"]:
                st.markdown(f"- {hs}")
    with b_col2:
        st.markdown("**Recommended Action Plan**")
        for step in brief["action_plan"]:
            st.markdown(f"- {step}")

        if summary["critical_count"] > 0:
            st.markdown("")
            if st.button("Auto-Fill Optimal Backups for All Open Gaps", type="primary", key="overview_autofill"):
                res = auto_fill_backup_covers(selected_year, selected_month)
                st.success(f"Assigned {res['assigned_count']} optimal backup cover(s)!")
                st.rerun()

# =============================================================================
# TAB 2: ALL 5 STAKEHOLDER ROSTER VIEWS
# =============================================================================
with tab_views:
    view_mode = st.radio(
        "Stakeholder View",
        ["Company-Wide", "Pod-Wise", "Brand-Wise", "Process-Wise", "Employee-Wise"],
        horizontal=True,
    )
    st.caption(
        "Legend: **W** Working | **WO** Weekly Off | **PH** Public Holiday | "
        "**PL** Planned Leave | **CO** Comp-Off | **UA** Unavailable"
    )

    if view_mode == "Company-Wide":
        df_company = build_employee_grid(selected_year, selected_month)
        day_cols = [c for c in df_company.columns if c not in ("Employee", "Role", "Pod")]
        st.dataframe(
            df_company.style.map(style_roster_cell, subset=day_cols),
            hide_index=True,
            height=540,
        )
        csv_data = df_company.to_csv(index=False).encode("utf-8")
        st.download_button(
            "Export Company Roster (CSV)",
            data=csv_data,
            file_name=f"roster_{selected_year}_{selected_month:02d}.csv",
            mime="text/csv",
        )

    elif view_mode == "Pod-Wise":
        pods = query_all("SELECT * FROM pods ORDER BY id;")
        pod_options = {p["name"]: p["id"] for p in pods}
        sel_pod_name = st.selectbox("Select Pod", list(pod_options.keys()))
        sel_pod_id = pod_options[sel_pod_name]

        lead_rows = query_all(
            "SELECT name FROM employees WHERE pod_id = ? AND role = 'Pod Lead';",
            (sel_pod_id,),
        )
        lead_name = lead_rows[0]["name"] if lead_rows else "Unassigned"
        pod_brands = query_all("SELECT name FROM brands WHERE pod_id = ? ORDER BY name;", (sel_pod_id,))
        pod_cov = [c for c in validation["daily_coverage"] if c["pod_id"] == sel_pod_id]
        pod_req = sum(1 for c in pod_cov if c["required"] > 0)
        pod_ok = sum(1 for c in pod_cov if c["status"] == "COVERED")
        pod_pct = round((pod_ok / pod_req) * 100, 1) if pod_req else 100.0

        c1, c2, c3 = st.columns(3)
        c1.info(f"**Pod Lead:** {lead_name}")
        c2.info(f"**Brands ({len(pod_brands)}):** {', '.join(b['name'] for b in pod_brands)}")
        c3.info(f"**Pod Coverage:** {pod_pct}% ({pod_ok}/{pod_req} slots)")

        df_pod = build_employee_grid(selected_year, selected_month, pod_id=sel_pod_id)
        day_cols = [c for c in df_pod.columns if c not in ("Employee", "Role", "Pod")]
        st.dataframe(df_pod.style.map(style_roster_cell, subset=day_cols), hide_index=True)

    elif view_mode == "Brand-Wise":
        brands = query_all(
            """
            SELECT b.*, p.name AS pod_name
            FROM brands b JOIN pods p ON b.pod_id = p.id
            ORDER BY b.name;
            """
        )
        brand_map = {f"{b['name']} ({b['pod_name'].split(' (')[0]})": b for b in brands}
        sel_brand_label = st.selectbox("Select Brand", list(brand_map.keys()))
        sel_brand = brand_map[sel_brand_label]

        brand_assign = query_all(
            """
            SELECT e.id AS employee_id, e.name AS employee_name, pr.code AS process_code
            FROM assignments a
            JOIN employees e ON a.employee_id = e.id
            JOIN processes pr ON a.process_id = pr.id
            WHERE a.brand_id = ?
            ORDER BY pr.code, e.name;
            """,
            (sel_brand["id"],),
        )
        unique_emps = sorted({a["employee_name"] for a in brand_assign})
        staffing_type = (
            "Single-Resource Brand"
            if len(unique_emps) == 1
            else f"Multi-Employee Brand ({len(unique_emps)} staff)"
        )

        brand_rules = query_all(
            """
            SELECT pr.code AS Process, r.calendar_type AS Calendar,
                   r.min_staff_weekday AS "Min Weekday", r.min_staff_sunday AS "Min Sunday"
            FROM brand_process_rules r
            JOIN processes pr ON r.process_id = pr.id
            WHERE r.brand_id = ?
            ORDER BY pr.code;
            """,
            (sel_brand["id"],),
        )

        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown(f"**Staffing Pattern:** {staffing_type} &nbsp;|&nbsp; **Pod:** {sel_brand['pod_name']}")
            if brand_assign:
                st.dataframe(
                    pd.DataFrame(brand_assign)[["process_code", "employee_name"]].rename(
                        columns={"process_code": "Process", "employee_name": "Assigned Employee"}
                    ),
                    hide_index=True,
                )
        with col_b:
            st.markdown("**Operating Calendar & Minimum Coverage Rules**")
            if brand_rules:
                st.dataframe(pd.DataFrame(brand_rules), hide_index=True)

        st.markdown("**Daily Process Coverage (`OK` Met, `GAP` 0 Staff, `LOW` Understaffed, `OFF` Closed)**")
        b_cov = [c for c in validation["daily_coverage"] if c["brand_id"] == sel_brand["id"]]
        proc_codes = sorted({c["process_code"] for c in b_cov})
        cov_lookup = {(c["process_code"], c["date"]): c for c in b_cov}

        cov_rows = []
        for pc in proc_codes:
            row = {"Process": pc}
            for d in month_dates:
                col_label = f"{d.day:02d} {DAY_NAMES[d.weekday()][:2]}"
                item = cov_lookup.get((pc, d.isoformat()))
                if not item or item["status"] == "NOT_REQUIRED":
                    row[col_label] = "OFF"
                elif item["status"] == "COVERED":
                    row[col_label] = f"OK ({item['actual']}/{item['required']})"
                elif item["status"] == "UNDERSTAFFED":
                    row[col_label] = f"LOW ({item['actual']}/{item['required']})"
                else:
                    row[col_label] = f"GAP (0/{item['required']})"
            cov_rows.append(row)

        df_bcov = pd.DataFrame(cov_rows)
        if not df_bcov.empty:
            day_cols = [c for c in df_bcov.columns if c != "Process"]
            st.dataframe(df_bcov.style.map(style_coverage_cell, subset=day_cols), hide_index=True)

        st.markdown("**Assigned Employees' Schedule**")
        emp_ids = list({a["employee_id"] for a in brand_assign})
        df_bemp = build_employee_grid(selected_year, selected_month, employee_ids=emp_ids)
        if not df_bemp.empty:
            day_cols = [c for c in df_bemp.columns if c not in ("Employee", "Role", "Pod")]
            st.dataframe(df_bemp.style.map(style_roster_cell, subset=day_cols), hide_index=True)

    elif view_mode == "Process-Wise":
        processes = query_all("SELECT * FROM processes ORDER BY code;")
        proc_map = {f"{p['code']} — {p['name']}": p for p in processes}
        sel_proc_label = st.selectbox("Select Process", list(proc_map.keys()))
        sel_proc = proc_map[sel_proc_label]

        p_cov = [c for c in validation["daily_coverage"] if c["process_id"] == sel_proc["id"]]
        brand_names = sorted({c["brand_name"] for c in p_cov})
        cov_lookup = {(c["brand_name"], c["date"]): c for c in p_cov}

        p_rows = []
        for bn in brand_names:
            row = {"Brand": bn}
            for d in month_dates:
                col_label = f"{d.day:02d} {DAY_NAMES[d.weekday()][:2]}"
                item = cov_lookup.get((bn, d.isoformat()))
                if not item or item["status"] == "NOT_REQUIRED":
                    row[col_label] = "OFF"
                elif item["status"] == "COVERED":
                    row[col_label] = f"OK ({item['actual']}/{item['required']})"
                elif item["status"] == "UNDERSTAFFED":
                    row[col_label] = f"LOW ({item['actual']}/{item['required']})"
                else:
                    row[col_label] = f"GAP (0/{item['required']})"
            p_rows.append(row)

        st.markdown(f"**Daily {sel_proc['code']} Coverage Across {len(brand_names)} Brands**")
        df_pcov = pd.DataFrame(p_rows)
        if not df_pcov.empty:
            day_cols = [c for c in df_pcov.columns if c != "Brand"]
            st.dataframe(
                df_pcov.style.map(style_coverage_cell, subset=day_cols),
                hide_index=True,
                height=440,
            )

    elif view_mode == "Employee-Wise":
        emps = query_all(
            """
            SELECT e.*, p.name AS pod_name
            FROM employees e JOIN pods p ON e.pod_id = p.id
            WHERE e.is_active = 1
            ORDER BY e.name;
            """
        )
        emp_map = {f"{e['name']} ({e['role']} — {e['pod_name'].split(' (')[0]})": e for e in emps}
        sel_emp_label = st.selectbox("Select Employee", list(emp_map.keys()))
        sel_emp = emp_map[sel_emp_label]

        emp_entries = query_all(
            """
            SELECT roster_date, status, is_manual_override, notes
            FROM roster_entries
            WHERE employee_id = ? AND roster_date BETWEEN ? AND ?
            ORDER BY roster_date;
            """,
            (sel_emp["id"], start_str, end_str),
        )
        emp_assigns = query_all(
            """
            SELECT b.name AS Brand, pr.code AS Process
            FROM assignments a
            JOIN brands b ON a.brand_id = b.id
            JOIN processes pr ON a.process_id = pr.id
            WHERE a.employee_id = ?
            ORDER BY b.name, pr.code;
            """,
            (sel_emp["id"],),
        )

        counts = pd.Series([r["status"] for r in emp_entries]).value_counts().to_dict()
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Working Days", counts.get("WORKING", 0))
        m2.metric("Weekly Offs", counts.get("WEEKLY_OFF", 0))
        m3.metric("Public Holidays", counts.get("PUBLIC_HOLIDAY", 0))
        m4.metric(
            "Leaves / Comp-Offs",
            counts.get("PLANNED_LEAVE", 0) + counts.get("COMP_OFF", 0) + counts.get("UNAVAILABLE", 0),
        )

        st.markdown(
            f"**Preferred Off:** {DAY_NAMES[sel_emp['preferred_weekly_off']]} &nbsp;|&nbsp; "
            f"**Max Days/Week:** {sel_emp['max_days_per_week']}"
        )
        if emp_assigns:
            assigned_str = ", ".join(f"{a['Brand']} ({a['Process']})" for a in emp_assigns)
            st.markdown(f"**Permanent Assignments:** {assigned_str}")
        else:
            st.markdown("**Permanent Assignments:** Pod oversight & escalation backup (Pod Lead)")

        holidays_map = get_holidays_map()
        table_rows = []
        for r in emp_entries:
            d_obj = date.fromisoformat(r["roster_date"])
            table_rows.append(
                {
                    "Date": r["roster_date"],
                    "Day": DAY_NAMES[d_obj.weekday()],
                    "Holiday": holidays_map.get(r["roster_date"], ""),
                    "Status": r["status"],
                    "Manual Edit": "Yes" if r["is_manual_override"] else "No",
                    "Notes": r["notes"],
                }
            )
        st.dataframe(pd.DataFrame(table_rows), hide_index=True, height=400)


# =============================================================================
# TAB 3: CONFLICTS, AUTO-FILL BACKUPS & SIDE-BY-SIDE PLAN COMPARISON
# =============================================================================
with tab_conflicts:
    conflicts = validation["conflicts"]
    gap_conflicts = [c for c in conflicts if c["category"] in ("COVERAGE_GAP", "UNDERSTAFFED")]

    # Quick Action Bar
    bar_l, bar_r = st.columns([2, 1])
    with bar_l:
        st.subheader(f"Conflict Inspector ({len(conflicts)} total issues)")
    with bar_r:
        if gap_conflicts:
            if st.button("Auto-Fill All Open Gaps (1 Click)", type="primary", key="tab3_autofill"):
                res = auto_fill_backup_covers(selected_year, selected_month)
                st.success(f"Auto-assigned {res['assigned_count']} backup cover(s)!")
                st.rerun()

    col_f1, col_f2, col_f3 = st.columns(3)
    sev_filter = col_f1.selectbox("Severity", ["ALL", "CRITICAL", "WARNING"], index=1)
    cats = sorted({c["category"] for c in conflicts})
    cat_filter = col_f2.selectbox("Category", ["ALL"] + cats)
    pods_in_conf = sorted({c["pod_name"] for c in conflicts})
    pod_filter = col_f3.selectbox("Pod", ["ALL"] + pods_in_conf)

    filtered = [
        c
        for c in conflicts
        if (sev_filter == "ALL" or c["severity"] == sev_filter)
        and (cat_filter == "ALL" or c["category"] == cat_filter)
        and (pod_filter == "ALL" or c["pod_name"] == pod_filter)
    ]

    if not filtered:
        st.success("No conflicts match the selected filters.")
    else:
        df_conf = pd.DataFrame(filtered)[
            ["severity", "date", "category", "pod_name", "brand_name", "process_code", "message"]
        ].rename(
            columns={
                "severity": "Severity",
                "date": "Date",
                "category": "Category",
                "pod_name": "Pod",
                "brand_name": "Brand",
                "process_code": "Process",
                "message": "Explanation",
            }
        )
        st.dataframe(df_conf, hide_index=True, height=300)

    # Manual Single-Gap Resolver
    st.divider()
    st.subheader("Resolve an Individual Coverage Gap")
    if not gap_conflicts:
        st.success("All required brand coverage slots are currently satisfied!")
    else:
        gap_options = {
            f"{c['date']} | {c['brand_name']} ({c['process_code']}) — {c['actual']}/{c['required']} staff": c
            for c in gap_conflicts
        }
        sel_gap_label = st.selectbox("Choose Coverage Gap", list(gap_options.keys()))
        sel_gap = gap_options[sel_gap_label]
        st.info(sel_gap["message"])

        recs = suggest_backups(sel_gap["brand_id"], sel_gap["process_id"], sel_gap["date"], limit=5)
        if recs:
            st.dataframe(
                pd.DataFrame(recs)[["name", "role", "pod_name", "brand_load", "score", "reason"]].rename(
                    columns={
                        "name": "Candidate",
                        "role": "Role",
                        "pod_name": "Pod",
                        "brand_load": "Active Brands",
                        "score": "Fit Score",
                        "reason": "Why Recommended",
                    }
                ),
                hide_index=True,
            )
            rec_choice_map = {f"{r['name']} ({r['role']} — Score {r['score']})": r["employee_id"] for r in recs}
            chosen_backup_label = st.selectbox("Select Backup to Assign", list(rec_choice_map.keys()))
            if st.button("Assign Selected 1-Day Backup"):
                assign_temporary_cover(
                    sel_gap["date"],
                    sel_gap["brand_id"],
                    sel_gap["process_id"],
                    rec_choice_map[chosen_backup_label],
                    notes="Manual backup selection",
                )
                st.success("Backup assigned!")
                st.rerun()

    if active_covers:
        with st.expander(f"Manage Active Temporary Backup Covers ({len(active_covers)})"):
            st.dataframe(
                pd.DataFrame(active_covers).rename(
                    columns={
                        "id": "ID",
                        "cover_date": "Date",
                        "brand_name": "Brand",
                        "process_code": "Process",
                        "employee_name": "Backup Employee",
                        "notes": "Notes",
                    }
                ),
                hide_index=True,
            )
            cover_del_map = {
                f"#{c['id']} — {c['cover_date']} {c['brand_name']} ({c['process_code']}) by {c['employee_name']}": c["id"]
                for c in active_covers
            }
            del_choice = st.selectbox("Remove Cover", list(cover_del_map.keys()))
            c_btn1, c_btn2 = st.columns(2)
            if c_btn1.button("Remove Selected Cover"):
                remove_temporary_cover(cover_del_map[del_choice], selected_year, selected_month)
                st.rerun()
            if c_btn2.button("Clear All Backup Covers for This Month"):
                execute_write(
                    "DELETE FROM temporary_covers WHERE cover_date BETWEEN ? AND ?;",
                    (start_str, end_str),
                )
                st.rerun()

    # Side-by-Side Plan Comparison
    st.divider()
    st.subheader("Compare Alternative Roster Plans")
    st.caption(
        "Simulate both scheduling strategies in memory before committing—compare client SLA protection "
        "against employee weekly-off preferences."
    )
    plans = compare_roster_plans(selected_year, selected_month)
    p_col1, p_col2 = st.columns(2)

    for col, p_key, accent in ((p_col1, "plan_a", "#4F46E5"), (p_col2, "plan_b", "#0EA5E9")):
        p = plans[p_key]
        with col:
            st.markdown(
                f"""
                <div class="kpi-card" style="border-top-color: {accent}; margin-bottom: 0.75rem;">
                    <div class="kpi-label">{p['title']}</div>
                    <div class="kpi-value">{p['coverage_pct']}% Coverage</div>
                    <div class="kpi-sub">{p['description']}</div>
                    <hr style="margin: 0.65rem 0; border: none; border-top: 1px solid #E2E8F0;" />
                    <div style="font-size: 0.88rem; color: #0F172A;">
                        <b>Critical Gaps:</b> {p['total_critical_gaps']}
                        &nbsp;|&nbsp;
                        <b>Preference Overrides:</b> {p['preference_overrides']}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button(f"Apply {p['title'].split(':')[0]}", key=f"apply_{p_key}"):
                generate_monthly_roster(
                    selected_year,
                    selected_month,
                    preserve_manual_overrides=False,
                    strategy=p["key"],
                )
                st.success(f"Applied {p['title']}!")
                st.rerun()


# =============================================================================
# TAB 4: HANDLE CHANGES, LIVE EDITS & PUBLISHED NOTIFICATION LOG
# =============================================================================
with tab_changes:
    col_left, col_right = st.columns([1.3, 1])

    all_emps = query_all(
        """
        SELECT e.id, e.name, e.role, p.name AS pod_name
        FROM employees e JOIN pods p ON e.pod_id = p.id
        WHERE e.is_active = 1
        ORDER BY e.name;
        """
    )
    emp_choice_map = {
        f"{e['name']} ({e['role']} — {e['pod_name'].split(' (')[0]})": e["id"] for e in all_emps
    }

    with col_left:
        st.subheader("Simulate & Apply Mid-Month Unavailability")
        st.caption(
            "Compare a single-resource agent (Priya Nair), a multi-brand agent (Pooja Sharma), "
            "and a shared-team agent (Harsh Vardhan) without rebuilding the full roster."
        )

        ch_emp_label = st.selectbox("Employee", list(emp_choice_map.keys()), key="ch_emp")
        ch_emp_id = emp_choice_map[ch_emp_label]
        ch_date = st.date_input(
            "Date of Leave / Unavailability",
            value=date(selected_year, selected_month, 15),
            min_value=month_dates[0],
            max_value=month_dates[-1],
            key="ch_date",
        )
        ch_type = st.selectbox("Absence Type", ["UNAVAILABLE", "PLANNED_LEAVE", "COMP_OFF"], key="ch_type")
        ch_note = st.text_input("Reason / Note", value="Emergency unavailability reported", key="ch_note")

        preview = simulate_unavailability_impact(ch_emp_id, ch_date.isoformat())
        st.markdown("**Live Impact Preview (Before Saving):**")
        if not preview["impacts"]:
            st.info("Pod Lead / oversight role — no direct brand gaps created.")
        else:
            for imp in preview["impacts"]:
                if imp["outcome"] == "NO_IMPACT_CLOSED":
                    st.info(f"**{imp['brand_name']} ({imp['process_code']})**: {imp['detail']}")
                elif imp["outcome"] == "COVERED_BY_TEAM":
                    st.success(f"**{imp['brand_name']} ({imp['process_code']})**: {imp['detail']}")
                else:
                    st.error(f"**{imp['brand_name']} ({imp['process_code']})**: {imp['detail']}")
                    if imp["recommended_backups"]:
                        top_names = ", ".join(
                            f"{b['name']} ({b['role']}, score {b['score']})"
                            for b in imp["recommended_backups"]
                        )
                        st.caption(f"Top suggested backups: {top_names}")

        if st.button("Apply Unavailability (Keep Rest of Roster Intact)", type="primary"):
            record_unavailability_and_update(ch_emp_id, ch_date.isoformat(), ch_type, ch_note)
            if is_published:
                st.warning("Roster is PUBLISHED — stakeholder notification logged below.")
            else:
                st.success("Unavailability applied and roster re-validated.")
            st.rerun()

        gap_impacts = [i for i in preview["impacts"] if i["outcome"] in ("GAP_CREATED", "UNDERSTAFFED")]
        if gap_impacts:
            st.markdown("**1-Click Backup Resolution for Affected Brands:**")
            for idx, imp in enumerate(gap_impacts):
                if imp["recommended_backups"]:
                    top_b = imp["recommended_backups"][0]
                    btn_label = (
                        f"Assign {top_b['name']} ({top_b['role']}) -> "
                        f"{imp['brand_name']} ({imp['process_code']}) on {ch_date.isoformat()}"
                    )
                    if st.button(btn_label, key=f"quick_cov_{idx}_{imp['brand_id']}_{imp['process_id']}"):
                        assign_temporary_cover(
                            ch_date.isoformat(),
                            imp["brand_id"],
                            imp["process_id"],
                            top_b["employee_id"],
                            notes="Quick backup for unavailability",
                        )
                        st.success("Backup cover assigned!")
                        st.rerun()

    with col_right:
        st.subheader("Manual Cell Override")
        st.caption("Edit any single day directly; conflicts are re-checked immediately.")

        ed_emp_label = st.selectbox("Employee to Edit", list(emp_choice_map.keys()), key="ed_emp")
        ed_emp_id = emp_choice_map[ed_emp_label]
        ed_date = st.date_input(
            "Date",
            value=date(selected_year, selected_month, 10),
            min_value=month_dates[0],
            max_value=month_dates[-1],
            key="ed_date",
        )
        curr_row = query_all(
            "SELECT status FROM roster_entries WHERE roster_date = ? AND employee_id = ?;",
            (ed_date.isoformat(), ed_emp_id),
        )
        curr_status = curr_row[0]["status"] if curr_row else "WORKING"
        st.caption(f"Current status on {ed_date.isoformat()}: **{curr_status}**")

        new_status = st.selectbox(
            "New Status",
            STATUS_OPTIONS,
            index=STATUS_OPTIONS.index(curr_status) if curr_status in STATUS_OPTIONS else 0,
            key="ed_status",
        )
        ed_note = st.text_input("Override Note", value="Manager manual adjustment", key="ed_note")

        if st.button("Save Override & Re-Validate"):
            update_roster_entry(ed_date.isoformat(), ed_emp_id, new_status, ed_note)
            st.success("Manual edit saved and validated!")
            st.rerun()

    # Change & Notification Audit Feed
    st.divider()
    st.subheader("Change & Stakeholder Notification Log")
    st.caption(
        "Tracks every roster generation, approval, backup assignment, and post-publish alert."
    )
    logs = get_change_logs(selected_year, selected_month, limit=25)
    if not logs:
        st.info("No change events logged for this month yet.")
    else:
        df_logs = pd.DataFrame(logs)[["created_at", "event_type", "summary", "notify_targets"]].rename(
            columns={
                "created_at": "Timestamp",
                "event_type": "Event",
                "summary": "Details",
                "notify_targets": "Stakeholders Notified",
            }
        )
        st.dataframe(df_logs, hide_index=True, height=260)


# =============================================================================
# TAB 5: DYNAMIC CONFIGURATION (NO CODE CHANGES NEEDED)
# =============================================================================
with tab_config:
    st.subheader("Configure Employees, Brands, Rules, Assignments & Holidays")
    st.caption("Changes save directly to SQLite. Regenerate the roster after structural updates.")

    pods_list = query_all("SELECT * FROM pods ORDER BY id;")
    pod_name_to_id = {p["name"]: p["id"] for p in pods_list}
    brands_list = query_all("SELECT * FROM brands ORDER BY name;")
    brand_name_to_id = {b["name"]: b["id"] for b in brands_list}
    procs_list = query_all("SELECT * FROM processes ORDER BY code;")
    proc_code_to_id = {f"{p['code']} ({p['name']})": p["id"] for p in procs_list}
    emps_list = query_all("SELECT * FROM employees WHERE is_active = 1 ORDER BY name;")
    emp_name_to_id = {e["name"]: e["id"] for e in emps_list}

    with st.expander("1. Edit Brand / Process Operating Rules", expanded=True):
        existing_rules = query_all(
            """
            SELECT r.id, b.name AS brand_name, pr.code AS process_code,
                   r.calendar_type, r.min_staff_weekday, r.min_staff_sunday
            FROM brand_process_rules r
            JOIN brands b ON r.brand_id = b.id
            JOIN processes pr ON r.process_id = pr.id
            ORDER BY b.name, pr.code;
            """
        )
        rule_map = {
            f"{r['brand_name']} — {r['process_code']} ({r['calendar_type']})": r for r in existing_rules
        }
        sel_rule_label = st.selectbox("Select Rule to Update", list(rule_map.keys()))
        sel_rule = rule_map[sel_rule_label]

        rc1, rc2, rc3 = st.columns(3)
        cal_keys = list(CALENDAR_LABELS.keys())
        new_cal = rc1.selectbox(
            "Operating Calendar",
            cal_keys,
            index=cal_keys.index(sel_rule["calendar_type"]),
            format_func=lambda k: CALENDAR_LABELS[k],
        )
        new_wk = rc2.number_input("Min Staff (Weekday)", min_value=0, max_value=10, value=sel_rule["min_staff_weekday"])
        new_sun = rc3.number_input("Min Staff (Sunday)", min_value=0, max_value=10, value=sel_rule["min_staff_sunday"])

        if st.button("Update Operating Rule"):
            execute_write(
                """
                UPDATE brand_process_rules
                SET calendar_type = ?, min_staff_weekday = ?, min_staff_sunday = ?
                WHERE id = ?;
                """,
                (new_cal, int(new_wk), int(new_sun), sel_rule["id"]),
            )
            st.success("Operating rule updated! Regenerate roster to reflect changes.")
            st.rerun()

    with st.expander("2. Manage Employee–Brand–Process Assignments"):
        ac1, ac2, ac3 = st.columns(3)
        a_emp = ac1.selectbox("Employee", list(emp_name_to_id.keys()), key="assign_emp")
        a_brand = ac2.selectbox("Brand", list(brand_name_to_id.keys()), key="assign_brand")
        a_proc = ac3.selectbox("Process", list(proc_code_to_id.keys()), key="assign_proc")

        if st.button("Add Assignment"):
            try:
                execute_write(
                    "INSERT INTO assignments (employee_id, brand_id, process_id) VALUES (?, ?, ?);",
                    (emp_name_to_id[a_emp], brand_name_to_id[a_brand], proc_code_to_id[a_proc]),
                )
                st.success(f"Assigned {a_emp} to {a_brand} ({a_proc}).")
                st.rerun()
            except sqlite3.IntegrityError:
                st.error("That exact assignment already exists.")

        current_assigns = query_all(
            """
            SELECT a.id, e.name AS employee_name, b.name AS brand_name, pr.code AS process_code
            FROM assignments a
            JOIN employees e ON a.employee_id = e.id
            JOIN brands b ON a.brand_id = b.id
            JOIN processes pr ON a.process_id = pr.id
            ORDER BY b.name, pr.code, e.name;
            """
        )
        del_assign_map = {
            f"{r['brand_name']} ({r['process_code']}) -> {r['employee_name']}": r["id"]
            for r in current_assigns
        }
        del_a_label = st.selectbox("Select Assignment to Remove", list(del_assign_map.keys()))
        if st.button("Remove Assignment"):
            execute_write("DELETE FROM assignments WHERE id = ?;", (del_assign_map[del_a_label],))
            st.success("Assignment removed.")
            st.rerun()

    with st.expander("3. Add New Employee"):
        ec1, ec2, ec3 = st.columns(3)
        new_emp_name = ec1.text_input("Full Name")
        new_emp_pod = ec2.selectbox("Pod", list(pod_name_to_id.keys()), key="new_emp_pod")
        new_emp_role = ec3.selectbox("Role", ["Agent", "Pod Lead"])
        new_emp_pref = st.selectbox("Preferred Weekly Off", list(range(7)), index=6, format_func=lambda i: DAY_NAMES[i])

        if st.button("Add Employee"):
            if not new_emp_name.strip():
                st.error("Please enter an employee name.")
            else:
                email_slug = new_emp_name.strip().lower().replace(" ", ".") + "@datastraw.demo"
                try:
                    execute_write(
                        """
                        INSERT INTO employees (name, email, pod_id, role, preferred_weekly_off)
                        VALUES (?, ?, ?, ?, ?);
                        """,
                        (new_emp_name.strip(), email_slug, pod_name_to_id[new_emp_pod], new_emp_role, new_emp_pref),
                    )
                    st.success(f"Added {new_emp_name.strip()} to {new_emp_pod}.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("An employee with that email already exists.")

    with st.expander("4. Add New Brand + Initial Process Rule"):
        bc1, bc2, bc3 = st.columns(3)
        new_b_name = bc1.text_input("Brand Name")
        new_b_pod = bc2.selectbox("Pod", list(pod_name_to_id.keys()), key="new_b_pod")
        new_b_cat = bc3.text_input("Category", value="D2C")

        br1, br2, br3 = st.columns(3)
        init_proc = br1.selectbox("Initial Process", list(proc_code_to_id.keys()), key="init_proc")
        init_cal = br2.selectbox(
            "Operating Calendar",
            list(CALENDAR_LABELS.keys()),
            format_func=lambda k: CALENDAR_LABELS[k],
            key="init_cal",
        )
        init_min = br3.number_input("Min Staff Required", min_value=1, max_value=5, value=1)

        if st.button("Create Brand & Rule"):
            if not new_b_name.strip():
                st.error("Please enter a brand name.")
            else:
                try:
                    b_id = execute_write(
                        "INSERT INTO brands (name, pod_id, category) VALUES (?, ?, ?);",
                        (new_b_name.strip(), pod_name_to_id[new_b_pod], new_b_cat.strip() or "D2C"),
                    )
                    execute_write(
                        """
                        INSERT INTO brand_process_rules
                        (brand_id, process_id, calendar_type, min_staff_weekday, min_staff_sunday)
                        VALUES (?, ?, ?, ?, ?);
                        """,
                        (
                            b_id,
                            proc_code_to_id[init_proc],
                            init_cal,
                            int(init_min),
                            0 if init_cal == "SUN_HOLIDAYS_OFF" else int(init_min),
                        ),
                    )
                    st.success(f"Created brand '{new_b_name.strip()}' with {init_proc} rule.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("A brand with that name already exists.")

    with st.expander("5. Public Holidays & Approved Leaves"):
        hc1, hc2 = st.columns(2)
        with hc1:
            st.markdown("**Public Holidays**")
            holidays = query_all("SELECT holiday_date AS Date, name AS Holiday FROM public_holidays ORDER BY holiday_date;")
            st.dataframe(pd.DataFrame(holidays), hide_index=True, height=220)
            new_h_date = st.date_input("Add Holiday Date", value=date(2026, 12, 31))
            new_h_name = st.text_input("Holiday Name", value="Year-End Holiday")
            if st.button("Add Public Holiday"):
                try:
                    execute_write(
                        "INSERT INTO public_holidays (holiday_date, name) VALUES (?, ?);",
                        (new_h_date.isoformat(), new_h_name.strip() or "Public Holiday"),
                    )
                    st.success("Holiday added! Regenerate roster to apply.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("A holiday already exists on that date.")

        with hc2:
            st.markdown("**Approved Leaves & Comp-Offs**")
            leaves = query_all(
                """
                SELECT l.leave_date AS Date, e.name AS Employee, l.leave_type AS Type, l.notes AS Notes
                FROM employee_leaves l
                JOIN employees e ON l.employee_id = e.id
                ORDER BY l.leave_date DESC;
                """
            )
            st.dataframe(pd.DataFrame(leaves), hide_index=True, height=220)