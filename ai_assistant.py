import json
import os
import urllib.error
import urllib.request
from collections import Counter, defaultdict

from dotenv import load_dotenv

load_dotenv()


def _build_structured_analysis(year: int, month: int, validation: dict) -> dict:
    """
    Deterministically analyze all conflicts and group them into clear operational root causes.
    Always runs reliably with zero external API dependency.
    """
    summary = validation["summary"]
    conflicts = validation["conflicts"]
    criticals = [c for c in conflicts if c["severity"] == "CRITICAL"]
    warnings = [c for c in conflicts if c["severity"] == "WARNING"]

    if not criticals and not warnings:
        return {
            "headline": f"All {summary['total_required_slots']} required slots are 100% covered with zero conflicts.",
            "root_causes": ["No structural gaps, leave clashes, or preference overrides detected."],
            "hotspots": [],
            "action_plan": [
                "Roster is ready to publish to Pod Leads and Agents.",
                "Monitor mid-month leave requests using Tab 3 (Handle Changes).",
            ],
        }

    # Group gaps by cause: Weekly-Off structural gap vs. Leave/Unavailability gap
    wo_gap_brands = Counter()
    leave_gap_events = []
    understaff_brands = Counter()
    other_criticals = []
    date_counter = Counter()
    pod_counter = Counter()

    for c in criticals:
        date_counter[c["date"]] += 1
        pod_counter[c["pod_name"].split(" (")[0]] += 1
        msg = c["message"]
        bp_label = f"{c['brand_name']} ({c['process_code']})"

        if c["category"] == "COVERAGE_GAP":
            if "(WEEKLY_OFF)" in msg:
                wo_gap_brands[bp_label] += 1
            elif any(k in msg for k in ("(PLANNED_LEAVE)", "(COMP_OFF)", "(UNAVAILABLE)")):
                leave_gap_events.append(c)
            else:
                other_criticals.append(c)
        elif c["category"] == "UNDERSTAFFED":
            understaff_brands[bp_label] += 1
        else:
            other_criticals.append(c)

    # Detect multi-brand ripple effects (same date + same employee causing 2+ brand gaps)
    ripple_map = defaultdict(set)
    for c in leave_gap_events:
        if c.get("employee_name") and c["employee_name"] != "Multiple / Unassigned":
            ripple_map[(c["date"], c["employee_name"])].add(c["brand_name"])

    root_causes = []
    if wo_gap_brands:
        total_wo = sum(wo_gap_brands.values())
        top_wo = ", ".join(f"{name} ({cnt}d)" for name, cnt in wo_gap_brands.most_common(4))
        root_causes.append(
            f"**Structural Single-Resource 7-Day Gaps ({total_wo} slots):** "
            f"Single agents cannot work 7 days/week without a weekly off. Top affected: {top_wo}."
        )

    if leave_gap_events:
        ripple_notes = [
            f"{emp} on {dt} impacts {len(brands)} brands ({', '.join(sorted(brands))})"
            for (dt, emp), brands in ripple_map.items()
            if len(brands) >= 2
        ]
        ripple_text = f" Multi-brand ripple detected: {'; '.join(ripple_notes)}." if ripple_notes else ""
        root_causes.append(
            f"**Leave / Comp-Off / Unavailability Gaps ({len(leave_gap_events)} slots):** "
            f"Approved absences on active client days require 1-day backup cover.{ripple_text}"
        )

    if understaff_brands:
        total_us = sum(understaff_brands.values())
        top_us = ", ".join(f"{name} ({cnt}d)" for name, cnt in understaff_brands.most_common(3))
        root_causes.append(
            f"**Multi-Staff Minimum Headcount Shortfalls ({total_us} slots):** "
            f"Shared queues dropped below required minimum staffing: {top_us}."
        )

    if other_criticals:
        root_causes.append(
            f"**Other Hard-Constraint Violations ({len(other_criticals)} issues):** "
            f"Includes leave clashes, overwork limits, or invalid backup assignments."
        )

    if warnings:
        pref_count = sum(1 for w in warnings if w["category"] == "PREFERENCE_VIOLATION")
        load_count = sum(1 for w in warnings if w["category"] == "HIGH_WORKLOAD")
        parts = []
        if pref_count:
            parts.append(f"{pref_count} preferred weekly-off overrides to protect client coverage")
        if load_count:
            parts.append(f"{load_count} high-workload days (3+ brands on one agent)")
        root_causes.append(f"**Soft Trade-Offs Logged ({len(warnings)} warnings):** {', '.join(parts)}.")

    # Top risk hotspots
    hotspots = []
    if date_counter:
        top_dates = ", ".join(f"{d} ({cnt} gaps)" for d, cnt in date_counter.most_common(3))
        hotspots.append(f"**Highest-Risk Dates:** {top_dates}")
    if pod_counter:
        top_pods = ", ".join(f"{p} ({cnt} issues)" for p, cnt in pod_counter.most_common(2))
        hotspots.append(f"**Pods Needing Most Attention:** {top_pods}")

    # Concrete prioritized action plan
    action_plan = []
    if criticals:
        action_plan.append(
            "**Immediate (1 Click):** Use **Auto-Fill Optimal Backups** in Tab 2 to cover open slots "
            "with same-pod agents and Pod Leads who are already working."
        )
    if wo_gap_brands:
        action_plan.append(
            f"**Medium-Term Fix:** Cross-train a secondary backup agent for the {len(wo_gap_brands)} "
            f"single-resource brand processes running 365-day/Sunday schedules so recurring Sunday gaps disappear."
        )
    if ripple_map:
        action_plan.append(
            "**Risk Reduction:** Avoid assigning 2+ active brands to a single agent without a designated pod backup."
        )
    if not criticals and warnings:
        action_plan.append(
            "**Ready to Publish:** Zero hard coverage gaps remain. Review soft preference overrides and publish."
        )

    headline = (
        f"Coverage is at {summary['coverage_pct']}% ({summary['covered_slots']}/{summary['total_required_slots']} slots) "
        f"with {summary['critical_count']} critical issue(s) and {summary['warning_count']} soft warning(s)."
    )

    return {
        "headline": headline,
        "root_causes": root_causes,
        "hotspots": hotspots,
        "action_plan": action_plan,
    }


def _call_optional_llm(structured: dict, year: int, month: int) -> str | None:
    """
    Optional OpenAI-compatible LLM narrative generator.
    Only activates if LLM_API_KEY (or OPENAI_API_KEY) is present in .env.
    """
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None

    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")

    prompt = (
        f"You are an Operations Planning Copilot for a D2C CX company reviewing the {year}-{month:02d} roster.\n"
        f"Write a crisp 3-sentence executive summary for the Operations Manager based strictly on these facts:\n"
        f"Headline: {structured['headline']}\n"
        f"Root causes: {' | '.join(structured['root_causes'])}\n"
        f"Hotspots: {' | '.join(structured['hotspots'])}\n"
        f"Do not invent any numbers or names."
    )

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "max_tokens": 180,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
    except (urllib.error.URLError, KeyError, IndexError, TimeoutError, json.JSONDecodeError):
        return None


def generate_ops_brief(year: int, month: int, validation: dict, use_llm: bool = False) -> dict:
    """Return a structured Operations Copilot briefing (deterministic + optional LLM narrative)."""
    structured = _build_structured_analysis(year, month, validation)
    llm_text = _call_optional_llm(structured, year, month) if use_llm else None

    return {
        "mode": "LLM-Enhanced Copilot" if llm_text else "Deterministic Ops Copilot",
        "headline": structured["headline"],
        "llm_narrative": llm_text,
        "root_causes": structured["root_causes"],
        "hotspots": structured["hotspots"],
        "action_plan": structured["action_plan"],
    }


if __name__ == "__main__":
    from validator import validate_month_roster

    report = validate_month_roster(2026, 12)
    brief = generate_ops_brief(2026, 12, report)
    print(f"[{brief['mode']}] {brief['headline']}")
    for rc in brief["root_causes"]:
        print("  -", rc)