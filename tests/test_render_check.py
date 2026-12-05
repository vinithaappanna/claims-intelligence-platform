import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("render_check", ROOT / "scripts" / "render_check.py")
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)


def section(tab, inner, active=True):
    return f'<body><section id="{tab}" class="{"active" if active else ""}">{inner}</section></body>'


def test_tab_ids_are_read_from_the_built_dashboard():
    html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    assert rc.tab_ids(html)[:2] == ["overview", "cost"] and "recs" in rc.tab_ids(html)
    assert rc.tab_ids("no tabs here") == []


def test_check_dom_passes_a_rendered_tab_and_flags_each_failure():
    assert rc.check_dom(section("cost", '<svg class="main-svg"></svg><p>PMPM $179</p>'), "cost") == []
    assert rc.check_dom(section("recs", '<div class="rec">1</div>'), "recs") == []
    assert rc.check_dom(section("x", "<table><tr><td>1</td></tr></table>"), "x") == []
    assert "not active" in rc.check_dom(section("cost", '<svg class="main-svg"></svg>', active=False), "cost")[0]
    assert "no rendered" in rc.check_dom(section("cost", "<p>empty</p>"), "cost")[0]
    assert "section not found" in rc.check_dom("<body></body>", "cost")[0]
    bad = rc.check_dom(section("cost", '<svg class="main-svg"></svg><div class="v">NaN</div> <p>$undefined</p>'), "cost")
    assert "NaN" in bad[0] and "undefined" in bad[0]


def test_script_text_is_not_mistaken_for_page_text():
    dom = section("cost", '<svg class="main-svg"></svg><script>var x = undefined; NaN</script>')
    assert rc.check_dom(dom, "cost") == []
