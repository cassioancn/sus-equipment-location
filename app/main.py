"""Entrypoint & Navigation Router for the SUS High-Complexity Equipment Location Platform."""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st

from app.components.state import render_sidebar_controls
from app.components.ui import LOGO_SUS_DARK, inject_editorial_css

st.set_page_config(
    page_title="Planejamento SUS — Localização Ótima de Equipamentos",
    page_icon=str(LOGO_SUS_DARK) if LOGO_SUS_DARK.exists() else None,
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_editorial_css()

if LOGO_SUS_DARK.exists():
    st.logo(str(LOGO_SUS_DARK), size="large")

pages = {
    "Diagnóstico": [
        st.Page("views/panorama.py", title="Panorama da Rede", icon=":material/public:", default=True),
        st.Page("views/auditoria.py", title="Auditoria da Rede", icon=":material/troubleshoot:"),
        st.Page("views/municipio.py", title="Raio-X Municipal", icon=":material/location_city:"),
    ],
    "Otimização (PO)": [
        st.Page("views/simulador.py", title="Simulador de Alocação", icon=":material/hub:"),
        st.Page("views/investimento.py", title="Curva de Investimento", icon=":material/trending_up:"),
    ],
    "Referência": [
        st.Page("views/metodologia.py", title="Metodologia & Dados", icon=":material/menu_book:"),
    ],
}

pg = st.navigation(pages, position="sidebar")

# Render shared global controls in sidebar cleanly below navigation
render_sidebar_controls()

pg.run()
