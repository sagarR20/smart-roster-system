from collections import defaultdict

import plotly.graph_objects as go
import streamlit as st


def inject_custom_css() -> None:
    """Inject clean SaaS-style CSS for cards, badges, tabs, and spacing."""
    st.markdown(
        """
        <style>
        /* Tighter, cleaner top spacing */
        .block-container {
            padding-top: 1.6rem;
            padding-bottom: 2.5rem;
            max-width: 1400px;
        }

        /* Hide default Streamlit footer and top colored decoration line */
        footer {visibility: hidden;}
        [data-testid="stDecoration"] {display: none;}

        /* Hero Header Banner */
        .hero-header {
            background: linear-gradient(135deg, #EEF2FF 0%, #F8FAFC 100%);
            border: 1px solid #E2E8F0;
            border-radius: 14px;
            padding: 1.25rem 1.5rem;
            margin-bottom: 1.25rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.75rem;
        }
        .hero-title {
            font-size: 1.6rem;
            font-weight: 700;
            color: #0F172A;
            margin: 0;
            letter-spacing: -0.02em;
        }
        .hero-subtitle {
            font-size: 0.92rem;
            color: #475569;
            margin: 0.2rem 0 0 0;
        }

        /* Status Pill Badges */
        .status-badge {
            display: inline-block;
            padding: 0.35rem 0.85rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 700;
            letter-spacing: 0.03em;
        }
        .badge-draft {
            background-color: #FEF3C7;
            color: #92400E;
            border: 1px solid #FDE68A;
        }
        .badge-published {
            background-color: #D1FAE5;
            color: #065F46;
            border: 1px solid #A7F3D0;
        }

        /* Custom SaaS KPI Cards */
        .kpi-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 1rem 1.2rem;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
            border-top: 4px solid #4F46E5;
        }
        .kpi-label {
            font-size: 0.78rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #64748B;
            margin-bottom: 0.3rem;
        }
        .kpi-value {
            font-size: 1.8rem;
            font-weight: 700;
            color: #0F172A;
            line-height: 1.15;
        }
        .kpi-sub {
            font-size: 0.8rem;
            color: #475569;
            margin-top: 0.3rem;
        }

        /* Cleaner Tab Styling */
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.5rem;
            border-bottom: 1px solid #E2E8F0;
        }
        .stTabs [data-baseweb="tab"] {
            padding: 0.6rem 1.1rem;
            border-radius: 8px 8px 0 0;
            font-weight: 600;
            color: #475569;
        }
        .stTabs [aria-selected="true"] {
            color: #4F46E5 !important;
            background-color: #EEF2FF;
        }

        /* Sidebar polish */
        [data-testid="stSidebar"] {
            border-right: 1px solid #E2E8F0;
        }

        /* AI Copilot Callout Box */
        .copilot-box {
            background-color: #F8FAFC;
            border: 1px solid #CBD5E1;
            border-left: 4px solid #4F46E5;
            border-radius: 10px;
            padding: 1rem 1.25rem;
            margin-bottom: 1rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str, value: str, subtext: str, accent_color: str = "#4F46E5"
) -> None:
    """Render a clean, bordered SaaS-style metric card."""
    st.markdown(
        f"""
        <div class="kpi-card" style="border-top-color: {accent_color};">
            <div class="kpi-label">{label}</div>
            <div class="kpi-value">{value}</div>
            <div class="kpi-sub">{subtext}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def build_daily_coverage_chart(daily_coverage: list[dict]) -> go.Figure:
    """
    Build an interactive stacked bar chart showing daily Covered vs. Uncovered slots
    across the month so risk spikes (e.g., Sundays, holidays, leave clusters) pop immediately.
    """
    by_date = defaultdict(lambda: {"covered": 0, "gaps": 0})
    for row in daily_coverage:
        if row["required"] == 0:
            continue
        if row["status"] == "COVERED":
            by_date[row["date"]]["covered"] += 1
        else:
            by_date[row["date"]]["gaps"] += 1

    dates_sorted = sorted(by_date.keys())
    covered_vals = [by_date[d]["covered"] for d in dates_sorted]
    gap_vals = [by_date[d]["gaps"] for d in dates_sorted]
    short_labels = [d[-2:] for d in dates_sorted]  # Day number: "01", "02", ...

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Covered Processes",
            x=short_labels,
            y=covered_vals,
            marker_color="#10B981",
            customdata=dates_sorted,
            hovertemplate="<b>%{customdata}</b><br>Covered: %{y} slots<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Gaps / Understaffed",
            x=short_labels,
            y=gap_vals,
            marker_color="#EF4444",
            customdata=dates_sorted,
            hovertemplate="<b>%{customdata}</b><br>Gaps: %{y} slots<extra></extra>",
        )
    )

    fig.update_layout(
        barmode="stack",
        title=dict(text="Daily Coverage Health Across Month", font=dict(size=15, color="#0F172A")),
        xaxis=dict(title="Day of Month", tickfont=dict(size=11)),
        yaxis=dict(title="Required Brand-Process Slots", gridcolor="#F1F5F9"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        height=310,
        margin=dict(l=20, r=20, t=55, b=35),
    )
    return fig


def build_pod_coverage_chart(daily_coverage: list[dict]) -> go.Figure:
    """Build a clean horizontal bar chart comparing coverage % across all operational pods."""
    by_pod = defaultdict(lambda: {"req": 0, "cov": 0})
    for row in daily_coverage:
        if row["required"] == 0:
            continue
        short_pod = row["pod_name"].split(" (")[0]
        by_pod[short_pod]["req"] += 1
        if row["status"] == "COVERED":
            by_pod[short_pod]["cov"] += 1

    pods = sorted(by_pod.keys(), reverse=True)
    pcts = [
        round((by_pod[p]["cov"] / by_pod[p]["req"]) * 100, 1) if by_pod[p]["req"] else 100.0
        for p in pods
    ]
    colors = [
        "#10B981" if pct >= 98 else ("#F59E0B" if pct >= 94 else "#EF4444")
        for pct in pcts
    ]

    fig = go.Figure(
        go.Bar(
            x=pcts,
            y=pods,
            orientation="h",
            marker_color=colors,
            text=[f"{p}%" for p in pcts],
            textposition="outside",
            hovertemplate="<b>%{y}</b><br>Coverage: %{x}%<extra></extra>",
        )
    )
    fig.update_layout(
        title=dict(text="Coverage Rate by Operational Pod", font=dict(size=15, color="#0F172A")),
        xaxis=dict(range=[0, 112], title="Coverage (%)", gridcolor="#F1F5F9"),
        yaxis=dict(title=""),
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        height=310,
        margin=dict(l=20, r=35, t=55, b=35),
    )
    return fig


if __name__ == "__main__":
    from validator import validate_month_roster

    report = validate_month_roster(2026, 12)
    fig_daily = build_daily_coverage_chart(report["daily_coverage"])
    fig_pod = build_pod_coverage_chart(report["daily_coverage"])
    print("ui_styles.py verified successfully!")
    print(f"  - Daily chart traces: {len(fig_daily.data)}")
    print(f"  - Pod chart bars: {len(fig_pod.data[0].y)}")