# Smart Roster Management System

A browser-based, constraint-driven monthly roster planning, validation, and operational recovery application built for multi-brand D2C customer experience (CX) operations teams.

- **Live Deployed Application:** _[Will be added right after deployment]_
- **Demo Walkthrough Video (3–5 min):** _[Will be added right after recording]_

---

## Approach Note

Multi-brand D2C roster planning breaks down in spreadsheets because **a brand's operating calendar** (e.g., 365-day Customer Support vs. Sundays-off NDR) is fundamentally different from **an individual employee's working schedule** (weekly offs, approved leaves, comp-offs, and workload limits).

This application models those layers independently in a normalized 12-table SQLite database, pairs a deterministic **priority-scored monthly scheduler** with a strict **hard-vs-soft constraint validator**, and layers on practical operational tools: interactive stakeholder views, side-by-side plan comparison, a live mid-month unavailability impact simulator, a ranked backup recommender with 1-click auto-fill, a Draft-to-Published audit log, and an AI Operations Copilot that diagnoses root causes of coverage gaps.

---

## Key Features

- **Centralized Operations Database (SQLite):** 32 employees across 4 operational pods (4 Pod Leads + 28 Agents), 23 D2C brands (~82.6% single-resource, ~17.4% multi-employee), 4 core processes (`CS`, `ACC`, `NDR`, `RET`), 50 configurable brand-process rules, and 54 assignments.
- **5 Stakeholder Roster Views:** Company-Wide (with CSV export), Pod-Wise, Brand-Wise (showing daily process coverage alongside staff schedules), Process-Wise, and Employee-Wise.
- **Deterministic Constraint Scheduler & Plan Comparison:** Supports both **Plan A (Coverage-First)** and **Plan B (Preference & Fairness-First)** so managers can inspect trade-offs (e.g., 96.1% coverage / 53 gaps vs. 94.4% coverage / 76 gaps in Dec 2026) before committing.
- **Strict Conflict Detection:** Separates `CRITICAL` violations (coverage gaps, understaffing, leave clashes, weekly overwork, invalid backup covers) from `WARNING` trade-offs (overridden preferred weekly offs, high daily brand load).
- **Mid-Month Change Handling Without Full Rebuilds:** Simulates unavailability impact in real time—distinguishing multi-staff brands absorbed by teammates from single-resource or multi-brand ripple gaps—and assigns 1-day backup covers without disturbing the rest of the month.
- **AI Operations Copilot:** Automatically groups conflicts by root cause (structural 7-day single-resource gaps vs. multi-brand leave ripples) and produces an actionable briefing. Runs 100% deterministically by default, with an optional OpenAI-compatible LLM narrative hook via `.env`.
- **Approval Workflow & Notification Log:** Tracks `DRAFT` vs. `PUBLISHED` roster states and logs stakeholder alerts (naming affected Pod Leads and agents) whenever a published roster changes.
- **Zero-Code Configuration:** Add/edit employees, brands, process calendars, staffing minimums, assignments, and public holidays directly from the UI.

---

## Architecture & Project Structure

~~~text
smart-roster-system/
├── .streamlit/
│   └── config.toml      # Custom SaaS theme configuration
├── app.py               # 5-tab Streamlit web UI & auto-bootstrapper
├── db.py                # Normalized 12-table SQLite schema & query helpers
├── seed_data.py         # Realistic 32-employee, 23-brand D2C sample dataset
├── validator.py         # Single source of truth for rules, conflict checks & backup scoring
├── scheduler.py         # Monthly solver, plan comparator, auto-fill & approval log
├── ai_assistant.py      # Deterministic Ops Copilot + optional LLM narrative integration
├── ui_styles.py         # Custom CSS cards/badges & interactive Plotly health charts
├── requirements.txt     # Python dependencies
├── .env.example         # Optional LLM environment configuration
└── README.md            # Documentation & architectural reasoning
~~~

---

## Local Setup Instructions

### Prerequisites
- Python 3.11+ (tested on Python 3.13)
- Git

### Steps
~~~bash
# 1. Clone the repository
git clone https://github.com/sagarR20/smart-roster-system.git
cd smart-roster-system

# 2. Create and activate a virtual environment
python -m venv venv
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# macOS / Linux:
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. (Optional) Configure an LLM API key for narrative summaries
cp .env.example .env

# 5. Launch the application (auto-seeds SQLite DB and generates Dec 2026 roster on first run)
streamlit run app.py
~~~

---

## Assumptions Documented

1. **Standard Operational Week:** Every employee has a configurable `max_days_per_week` (default `6`), ensuring at least 1 weekly off per full ISO week rather than silently scheduling 7-day streaks.
2. **Operating Calendar Precedence:** Three standard D2C calendar types are modeled—`365_DAYS`, `DAILY_EX_HOLIDAYS`, and `SUN_HOLIDAYS_OFF`—with independent weekday and Sunday minimum staffing counts per brand-process pair.
3. **Pod Lead Role:** Pod Leads oversee pod operations and serve as high-priority escalation backups (`+35` fit score within their own pod) rather than owning routine daily brand queues.
4. **Temporary Covers vs. Permanent Assignments:** Short-term 1-day coverage fixes are stored in `temporary_covers` so emergency backups never corrupt permanent brand ownership records.
5. **Sample Dataset Design:** Deliberately includes realistic operational edge cases—such as single-resource `365_DAYS` brands (e.g., *DermaLeaf*, *BeanForge Roasters*), multi-brand agents (*Pooja Sharma*, *Kavya Bansal*), and shared-queue teams (*VitalFuel Nutrition*, *NestIQ SmartHome*, *UrbanThread D2C*)—so conflict detection and recovery can be tested immediately.

---

## Tell Us How You Think

### 1. How did you model employees, brands, processes, pods, and their relationships?
I normalized the domain into **12 relational SQLite tables** with foreign-key integrity and explicit separation between organizational structure, client SLAs, and daily schedules:
- **Organization (`pods`, `employees`, `brands`, `processes`):** Each employee and brand belongs to one operational pod. Pod leadership is modeled via `employees.role = 'Pod Lead'` rather than a circular `pods.lead_employee_id` foreign key, keeping insertions and updates clean.
- **Client SLAs (`brand_process_rules`):** Links `(brand_id, process_id)` to a `calendar_type` (`365_DAYS`, `DAILY_EX_HOLIDAYS`, `SUN_HOLIDAYS_OFF`) plus `min_staff_weekday` and `min_staff_sunday`. This allows a single brand to run `CS` 365 days/year while its `NDR` takes Sundays and holidays off.
- **Staffing Allocation (`assignments`):** A many-to-many junction linking `(employee_id, brand_id, process_id)`. This naturally handles single-resource brands, agents managing multiple brands, multi-person brands split by process, and multiple agents sharing the same process without schema changes.
- **Schedule & Operations (`public_holidays`, `employee_leaves`, `roster_entries`, `temporary_covers`, `roster_approvals`, `change_logs`):** Keeps permanent rules distinct from monthly schedules, 1-day backup overrides, and post-publish audit events.

### 2. How does your system generate a roster and determine whether it satisfies the required constraints?
Roster generation (`scheduler.py`) runs in **4 deterministic stages**:
1. **Lock hard inputs:** Preserve approved leaves/comp-offs (`employee_leaves`) and any manager manual overrides.
2. **Apply public holidays:** On a public holiday, employees are automatically marked `PUBLIC_HOLIDAY` only if *none* of their assigned brand-process rules require coverage that day.
3. **Priority-scored weekly-off placement:** For each operational week, every candidate day for an employee is scored using a strict priority tuple `(blackouts_added, understaff_added, pref_penalty, fairness_penalty, weekday)`. In **Coverage-First** mode, preventing a brand blackout strictly outweighs honoring a preferred weekly-off day; in **Preference-First** mode, preferences rank first so managers can compare trade-offs side by side.
4. **Independent validation (`validator.py`):** Both generated rosters and manual edits pass through the exact same validation engine, which evaluates every `(date, brand, process)` slot against `required_staff_for_rule()` and checks employee-level rules (leave conflicts, `max_days_per_week`, preference overrides, and high multi-brand workload).

### 3. How did you handle the difference between single-resource brands and brands with multiple employees?
Rather than hardcoding separate logic branches, the data model and solver handle both organically through the cardinality of `assignments` per `(brand_id, process_id)`:
- **Shared-process multi-employee teams** (e.g., *VitalFuel Nutrition* and *NestIQ SmartHome*): Employees with teammates are evaluated first per week, and the scoring tuple automatically staggers their weekly offs onto different days so `after_staff >= required` remains true with zero coverage gaps.
- **Separate-process multi-employee brands** (e.g., *VelvetSkin Flagship*): Each employee is evaluated against only their own assigned process calendar, so `NDR` (Sundays off) can automatically shift its agent's off to Sunday while `CS` (`365_DAYS`) flags its unavoidable weekly-off backup need.
- **Single-resource brands:** If the brand operates `SUN_HOLIDAYS_OFF`, the solver aligns the sole agent's weekly off to Sunday for 100% coverage. If the brand operates 7 days (`365_DAYS` or `DAILY_EX_HOLIDAYS`), one employee cannot legally work 7 days straight, so the system preserves the employee's weekly off and explicitly flags the resulting gap for backup assignment.

### 4. What happens when an employee manages all processes for a brand but is unavailable on a required working day?
1. In **Tab 4 (Handle Changes & Audit Log)**, selecting the employee and date triggers `simulate_unavailability_impact()` *before* saving—immediately previewing every brand and process impacted (including multi-brand ripple effects, such as *Pooja Sharma* impacting both *StrideLab* and *KnitTheory* simultaneously).
2. Clicking **Apply Unavailability** updates `employee_leaves` and `roster_entries` for just that single day without rebuilding or disrupting the rest of the team's monthly schedule. If the roster is already `PUBLISHED`, a `PUBLISHED_CHANGE_ALERT` naming the employee and their Pod Lead is written to `change_logs`.
3. `suggest_backups()` scores all currently `WORKING` employees using transparent criteria (`+40` Same Pod, `+35` Pod Lead escalation cover, `+25` trained on the same process, `-10` per active brand load), enabling 1-click assignment of a temporary 1-day cover in `temporary_covers` that immediately clears the conflict.

### 5. How does your system handle conflicting requirements or insufficient staffing?
The system **never silently generates an invalid roster** or secretly violates labor limits (like removing an employee's weekly off to hide a 7-day staffing shortage). Instead:
- Hard constraints (`COVERAGE_GAP`, `UNDERSTAFFED`, `LEAVE_CONFLICT`, `OVERWORK_VIOLATION`, `INVALID_COVER`) are surfaced as **`CRITICAL`** red flags with exact dates, brands, and reasons.
- Soft trade-offs (`PREFERENCE_VIOLATION`, `HIGH_WORKLOAD`) are surfaced separately as **`WARNING`** flags (for example, when *Kabir Malhotra*'s preferred Wednesday off is moved to Sunday so *VelvetSkin Flagship NDR* stays covered).
- The **AI Operations Copilot** groups all conflicts by root cause and highlights risk hotspots, while **1-Click Auto-Fill Backups** lets the manager resolve open gaps systematically under a daily per-employee backup cap.

### 6. Which parts of the process did you automate, and which did you leave under human control? Why?
- **Automated:** Monthly baseline roster generation, holiday calendar resolution, staggered weekly-off placement, full-month conflict validation, unavailability ripple-impact detection, ranked backup scoring, and post-publish change logging. These tasks are repetitive, error-prone at 30+ staff × 31 days, and governed by objective rules.
- **Human-controlled:** Choosing between Coverage-First vs. Preference-First strategy, approving final backup assignments (or triggering Auto-Fill), applying manual cell overrides, approving/publishing the roster, and modifying structural client SLAs or permanent brand assignments. Operations managers hold crucial real-world context (client VIP sensitivity, agent burnout, pending hiring) that software should inform rather than silently override.

### 7. If the company doubled its team and brand count, what would you change about your solution?
At 60+ employees and 45+ brands (~2,000+ daily slots/month), I would make four targeted upgrades:
1. **Database:** Migrate from local SQLite to managed **PostgreSQL (e.g., Supabase)** with connection pooling and row-level security so multiple Pod Leads and ops managers can edit concurrently without file-locking contention.
2. **Optimization Engine:** Upgrade the greedy priority-scoring heuristic to an exact constraint solver like **Google OR-Tools (CP-SAT)** to enforce global multi-week fairness (e.g., equal Sunday offs per quarter across pods) and cross-brand skill-matrix balancing in milliseconds.
3. **Architecture & Auth:** Decouple the scheduling/validation engine into a **FastAPI** backend with role-based access control (Admin, Ops Manager, Pod Lead, Read-Only Agent views) and move the UI to React/Next.js for snappier grid editing.
4. **Integrations:** Connect `change_logs` to real **Slack/WhatsApp/Email webhooks** and sync approved leaves automatically from HRMS (e.g., Keka).

### 8. If you had one additional week to work on this, what would you improve first?
1. **Formal Skill Matrix & Shift Timings:** Extend `assignments` with secondary cross-trained backup certifications and support shift windows (Morning / General / Night) so incompatible overlapping shifts are validated at the hour level, not just day level.
2. **Rolling Multi-Month Fairness & Comp-Off Ledger:** Automatically credit a `COMP_OFF` balance whenever an agent works a `365_DAYS` public holiday or Sunday, and track fair Sunday-off rotation across consecutive months.
3. **Automated Unit Test Suite:** Add a `pytest` suite covering edge cases (leap years, 5-Sunday months, cascading multi-brand leaves, and manual override preservation) plus an Excel (`.xlsx`) export formatted with conditional color coding for Pod Leads.