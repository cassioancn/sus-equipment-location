"""Editorial Design System for the SUS Equipment Location Platform."""

from __future__ import annotations

import base64
from pathlib import Path

import streamlit as st

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
LOGO_SUS_DARK = ASSETS_DIR / "logo_sus_dark.svg"


def _logo_data_uri() -> str:
    if not LOGO_SUS_DARK.exists():
        return ""
    b64 = base64.b64encode(LOGO_SUS_DARK.read_bytes()).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def inject_editorial_css() -> None:
    st.markdown(
        """
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');

            html, body, [class*="css"] {
                font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            }
            h1, h2, h3, .page-title, .kpi-value {
                font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
                letter-spacing: -0.02em;
            }
            .block-container {
                padding-top: 1.4rem !important;
                padding-bottom: 3rem !important;
                max-width: 1380px;
            }

            /* Clean glassmorphic top chrome, hide Deploy button */
            header[data-testid="stHeader"] {
                background: rgba(8, 13, 26, 0.82) !important;
                backdrop-filter: blur(8px);
                border-bottom: 1px solid rgba(148, 163, 184, 0.08);
            }
            [data-testid="stAppDeployButton"] {
                display: none !important;
            }

            /* Sidebar polish */
            section[data-testid="stSidebar"] {
                background-color: #0b1220 !important;
                border-right: 1px solid rgba(148, 163, 184, 0.12);
            }
            section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {
                padding: 0.9rem 1rem 0.75rem 1rem !important;
                border-bottom: 1px solid rgba(148, 163, 184, 0.10);
                margin-bottom: 0.25rem;
            }
            section[data-testid="stSidebar"] [data-testid="stLogo"] {
                height: 2.2rem !important;
                width: auto !important;
            }
            section[data-testid="stSidebar"] [data-testid="stSidebarNav"] {
                padding-top: 0.35rem;
            }
            section[data-testid="stSidebar"] [data-testid="stSidebarNavSeparator"] {
                border-color: rgba(148, 163, 184, 0.10) !important;
            }
            section[data-testid="stSidebar"] [data-testid="stNavSectionHeader"] {
                font-size: 0.68rem !important;
                font-weight: 700 !important;
                letter-spacing: 0.10em !important;
                text-transform: uppercase !important;
                color: #64748b !important;
                padding-top: 0.75rem !important;
                padding-bottom: 0.25rem !important;
            }
            section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] {
                border-radius: 8px !important;
                margin: 2px 6px !important;
                padding: 0.42rem 0.65rem !important;
                font-size: 0.88rem !important;
                font-weight: 500 !important;
                color: #cbd5e1 !important;
                transition: background-color 0.15s ease, color 0.15s ease;
            }
            section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"]:hover {
                background-color: rgba(56, 189, 248, 0.08) !important;
                color: #f8fafc !important;
            }
            section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"][aria-current="page"] {
                background: linear-gradient(90deg, rgba(14, 165, 233, 0.18) 0%, rgba(14, 165, 233, 0.06) 100%) !important;
                border-left: 2.5px solid #38bdf8 !important;
                color: #f8fafc !important;
                font-weight: 600 !important;
            }
            .sb-brand {
                display: flex;
                align-items: center;
                gap: 12px;
                padding: 4px 4px 12px 4px;
                margin-bottom: 6px;
                border-bottom: 1px solid rgba(148, 163, 184, 0.12);
            }
            .sb-brand img {
                height: 30px;
                width: auto;
            }
            .sb-brand-title {
                font-family: 'Plus Jakarta Sans', sans-serif;
                font-size: 0.94rem;
                font-weight: 700;
                color: #f8fafc;
                line-height: 1.15;
            }
            .sb-brand-sub {
                font-size: 0.72rem;
                color: #64748b;
                margin-top: 2px;
            }
            .sb-section-label {
                font-size: 0.68rem;
                font-weight: 700;
                letter-spacing: 0.10em;
                text-transform: uppercase;
                color: #64748b;
                margin: 14px 0 8px 0;
            }
            .sb-meta-card {
                background: rgba(15, 23, 42, 0.7);
                border: 1px solid rgba(148, 163, 184, 0.12);
                border-radius: 10px;
                padding: 10px 12px;
                margin-top: 12px;
                font-size: 0.76rem;
                color: #94a3b8;
                line-height: 1.55;
            }
            .sb-meta-card b {
                color: #e2e8f0;
            }

            /* Editorial Page Header */
            .page-header {
                display: flex;
                justify-content: space-between;
                align-items: flex-end;
                gap: 20px;
                padding-bottom: 16px;
                margin-bottom: 20px;
                border-bottom: 1px solid rgba(148, 163, 184, 0.14);
            }
            .page-eyebrow {
                font-size: 0.72rem;
                font-weight: 700;
                letter-spacing: 0.11em;
                text-transform: uppercase;
                color: #38bdf8;
                margin-bottom: 6px;
            }
            .page-title {
                font-size: 1.75rem;
                font-weight: 700;
                color: #f8fafc;
                margin: 0;
                line-height: 1.2;
            }
            .page-subtitle {
                font-size: 0.90rem;
                color: #94a3b8;
                margin: 6px 0 0 0;
                max-width: 820px;
                line-height: 1.45;
            }
            .page-logo {
                display: flex;
                flex-direction: column;
                align-items: flex-end;
                flex-shrink: 0;
            }
            .page-logo img {
                height: 36px;
                width: auto;
                opacity: 0.94;
            }
            .page-logo-caption {
                font-size: 0.68rem;
                color: #64748b;
                margin-top: 4px;
                letter-spacing: 0.04em;
                text-transform: uppercase;
            }

            /* Refined KPI Grid Cards — strictly equal height & crisp depth */
            .kpi-card {
                background: linear-gradient(180deg, rgba(17, 25, 42, 0.94) 0%, rgba(11, 18, 32, 0.94) 100%);
                border: 1px solid rgba(148, 163, 184, 0.13);
                border-radius: 12px;
                padding: 16px 18px;
                min-height: 118px;
                display: flex;
                flex-direction: column;
                justify-content: space-between;
                box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04), 0 4px 18px rgba(0, 0, 0, 0.22);
                transition: border-color 0.2s ease, transform 0.15s ease;
            }
            .kpi-card:hover {
                border-color: rgba(56, 189, 248, 0.38);
            }
            .kpi-label {
                font-size: 0.71rem;
                font-weight: 600;
                letter-spacing: 0.06em;
                text-transform: uppercase;
                color: #94a3b8;
                margin-bottom: 6px;
            }
            .kpi-value {
                font-size: 1.54rem;
                font-weight: 700;
                color: #f8fafc;
                font-variant-numeric: tabular-nums;
                line-height: 1.18;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }
            .kpi-sub {
                margin-top: 8px;
                font-size: 0.78rem;
                color: #94a3b8;
                display: flex;
                flex-wrap: wrap;
                align-items: center;
                gap: 6px;
                font-variant-numeric: tabular-nums;
            }
            .kpi-pill {
                display: inline-block;
                padding: 2px 8px;
                border-radius: 999px;
                font-size: 0.74rem;
                font-weight: 600;
            }
            .kpi-pill-pos {
                background: rgba(16, 185, 129, 0.14);
                color: #34d399;
                border: 1px solid rgba(16, 185, 129, 0.28);
            }
            .kpi-pill-neg {
                background: rgba(244, 63, 94, 0.14);
                color: #fb7185;
                border: 1px solid rgba(244, 63, 94, 0.28);
            }
            .kpi-pill-warn {
                background: rgba(245, 158, 11, 0.14);
                color: #fbbf24;
                border: 1px solid rgba(245, 158, 11, 0.28);
            }
            .kpi-pill-neutral {
                background: rgba(56, 189, 248, 0.12);
                color: #7dd3fc;
                border: 1px solid rgba(56, 189, 248, 0.22);
            }

            /* Executive Callout Strip */
            .brief-strip {
                background: rgba(15, 23, 42, 0.65);
                border: 1px solid rgba(148, 163, 184, 0.13);
                border-left: 3px solid #38bdf8;
                border-radius: 10px;
                padding: 14px 18px;
                margin: 16px 0 20px 0;
            }
            .brief-title {
                font-size: 0.72rem;
                font-weight: 700;
                letter-spacing: 0.09em;
                text-transform: uppercase;
                color: #38bdf8;
                margin-bottom: 8px;
            }
            .brief-list {
                margin: 0;
                padding-left: 18px;
                color: #cbd5e1;
                font-size: 0.87rem;
                line-height: 1.6;
            }
            .brief-list b, .brief-list strong {
                color: #f8fafc;
            }

            /* Clean Tabs */
            div[data-baseweb="tab-list"] {
                gap: 6px !important;
                border-bottom: 1px solid rgba(148, 163, 184, 0.14) !important;
                margin-bottom: 14px !important;
            }
            button[data-baseweb="tab"] {
                background: transparent !important;
                border: none !important;
                border-bottom: 2px solid transparent !important;
                border-radius: 0 !important;
                padding: 10px 16px !important;
                font-size: 0.88rem !important;
                font-weight: 500 !important;
                color: #94a3b8 !important;
            }
            button[data-baseweb="tab"][aria-selected="true"] {
                color: #f8fafc !important;
                font-weight: 600 !important;
                border-bottom-color: #38bdf8 !important;
            }

            /* Clean section title */
            .section-heading {
                font-family: 'Plus Jakarta Sans', sans-serif;
                font-size: 1.05rem;
                font-weight: 600;
                color: #f1f5f9;
                margin: 6px 0 4px 0;
            }
            .section-caption {
                font-size: 0.83rem;
                color: #94a3b8;
                margin: 0 0 12px 0;
            }

            /* Map Legend Chips */
            .map-legend {
                display: flex;
                flex-wrap: wrap;
                gap: 14px;
                align-items: center;
                font-size: 0.78rem;
                color: #cbd5e1;
                margin: 4px 0 10px 0;
            }
            .map-dot {
                display: inline-block;
                width: 10px;
                height: 10px;
                border-radius: 50%;
                margin-right: 6px;
                vertical-align: middle;
            }

            /* Framed chart & map surfaces */
            [data-testid="stPlotlyChart"],
            [data-testid="stDeckGlJsonChart"] {
                border-radius: 12px;
                overflow: hidden;
                border: 1px solid rgba(148, 163, 184, 0.12);
                background: rgba(11, 18, 32, 0.55);
            }

            /* Subtle table container rounding */
            [data-testid="stDataFrame"] {
                border-radius: 10px;
                overflow: hidden;
                border: 1px solid rgba(148, 163, 184, 0.12);
            }

            /* Hide default Streamlit deploy/footer noise */
            footer, [data-testid="stStatusWidget"] {
                visibility: hidden;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(eyebrow: str, title: str, subtitle: str, show_sus_logo: bool = True) -> None:
    logo_html = ""
    if show_sus_logo:
        uri = _logo_data_uri()
        if uri:
            logo_html = (
                f'<div class="page-logo">'
                f'<img src="{uri}" alt="SUS">'
                f'<div class="page-logo-caption">Dados Abertos DATASUS</div>'
                f'</div>'
            )
    st.markdown(
        f'<div class="page-header">'
        f'<div>'
        f'<div class="page-eyebrow">{eyebrow}</div>'
        f'<h1 class="page-title">{title}</h1>'
        f'<p class="page-subtitle">{subtitle}</p>'
        f'</div>'
        f'{logo_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_kpi_card(
    label: str,
    value: str,
    subtext: str = "",
    pill_text: str = "",
    pill_tone: str = "neutral",
) -> None:
    pill_html = f'<span class="kpi-pill kpi-pill-{pill_tone}">{pill_text}</span>' if pill_text else ""
    sub_html = f'<span>{subtext}</span>' if subtext else ""
    footer_html = f'<div class="kpi-sub">{pill_html}{sub_html}</div>' if (pill_html or sub_html) else ""
    st.markdown(
        f'<div class="kpi-card">'
        f'<div>'
        f'<div class="kpi-label">{label}</div>'
        f'<div class="kpi-value" title="{value}">{value}</div>'
        f'</div>'
        f'{footer_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_executive_brief(title: str, bullets: list[str]) -> None:
    import re

    items_html = []
    for b in bullets:
        # Convert simple markdown **bold** to <strong>
        html_b = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", b)
        items_html.append(f"<li>{html_b}</li>")
    st.markdown(
        f'<div class="brief-strip">'
        f'<div class="brief-title">{title}</div>'
        f'<ul class="brief-list">{"".join(items_html)}</ul>'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_section_heading(title: str, caption: str = "") -> None:
    cap_html = f'<p class="section-caption">{caption}</p>' if caption else ""
    st.markdown(f'<div class="section-heading">{title}</div>{cap_html}', unsafe_allow_html=True)
