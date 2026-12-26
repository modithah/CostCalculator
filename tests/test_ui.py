import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

from tests.conftest import ROOT


def test_ui_optimises_bundled_example():
    at = AppTest.from_file(str(ROOT / "src/docdesign/ui/app.py"), default_timeout=300)
    at.run()
    assert not at.exception
    at.sidebar.number_input[0].set_value(2)  # N non-improving restarts
    at.sidebar.button[0].click()
    at.run()
    assert not at.exception
    assert not at.error
    assert any("restarts" in s.value for s in at.success)
    labels = [m.label for m in at.metric]
    assert labels == ["Loss", "Query cost", "Storage", "Depth", "Heterogeneity"]
    import json

    design_names = list(json.loads(at.json[0].value))
    table_names = list(at.dataframe[0].value["collection"])
    assert sorted(table_names) == sorted(design_names)
    assert len(set(table_names)) == len(table_names)
