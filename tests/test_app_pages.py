"""Smoke tests verifying st.navigation router and all 6 editorial views render without runtime exceptions."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from src.config import PROJECT_ROOT


def test_navigation_and_all_views_render_cleanly():
    main_path = PROJECT_ROOT / "app" / "main.py"
    assert main_path.exists(), "Missing app/main.py"

    # 1. Default entrypoint renders Panorama via st.navigation
    at = AppTest.from_file(str(main_path), default_timeout=45).run()
    assert not at.exception, f"Exception rendering default view via app/main.py: {at.exception}"

    # 2. Switch across all remaining registered views via st.navigation
    nav_views = [
        "views/auditoria.py",
        "views/municipio.py",
        "views/simulador.py",
        "views/investimento.py",
        "views/metodologia.py",
    ]
    for rel in nav_views:
        abs_v = PROJECT_ROOT / "app" / rel
        assert abs_v.exists(), f"Missing view file: app/{rel}"
        at = at.switch_page(rel).run()
        assert not at.exception, f"Exception rendering {rel} via st.navigation: {at.exception}"
