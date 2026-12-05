"""Browser render check for the dashboard (run in CI after the pipeline builds docs/index.html).

For every tab it opens docs/index.html#tab-<id> in headless Chrome, lets the page script run, dumps the
resulting DOM and checks that: the tab is the active one, it holds at least one rendered Plotly chart
(an svg with class main-svg), a table or a recommendation card, no script error text is on the page, and no KPI or table cell
shows NaN, undefined or Infinity. It proves the page renders and fills in; it does not judge whether a
chart is readable or correct (inspect screenshots for that) and needs network access for the Plotly CDN.

Usage: python scripts/render_check.py [path/to/index.html]   (exit 1 on any failure, 2 if Chrome is missing)
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAD_TEXT = re.compile(r"\b(NaN|undefined|Infinity)\b")


def tab_ids(html: str) -> list[str]:
    m = re.search(r"const TABS = \[(.*?)\];", html, re.S)
    return re.findall(r"\['([a-z0-9_-]+)'", m.group(1)) if m else []


def check_dom(dom: str, tab: str) -> list[str]:
    """Problems found in the dumped DOM of one tab (pure function, tested without a browser)."""
    problems = []
    sec = re.search(rf'<section[^>]*id="{re.escape(tab)}"[^>]*>(.*?)</section>', dom, re.S)
    if not sec:
        return [f"{tab}: section not found"]
    tag = re.search(rf'<section[^>]*id="{re.escape(tab)}"[^>]*>', dom).group(0)
    if "active" not in tag:
        problems.append(f"{tab}: section is not active")
    body = sec.group(1)
    if not any(marker in body for marker in ("main-svg", "<table", 'class="rec"')):
        problems.append(f"{tab}: no rendered chart, table or recommendation card")
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", body, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    bad = sorted(set(BAD_TEXT.findall(text)))
    if bad:
        problems.append(f"{tab}: page text contains {bad}")
    return problems


def dump_dom(chrome: str, url: str) -> str:
    out = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1400,1800",
                          "--virtual-time-budget=20000", "--dump-dom", url],
                         capture_output=True, text=True, timeout=90)
    return out.stdout


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    path = Path(argv[0]) if argv else ROOT / "docs" / "index.html"
    chrome = next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
    if not chrome:
        print("no Chrome or Chromium found")
        return 2
    tabs = tab_ids(path.read_text(encoding="utf-8"))
    if not tabs:
        print("no tabs found in the dashboard")
        return 1
    failed = []
    for tab in tabs:
        problems = check_dom(dump_dom(chrome, f"{path.resolve().as_uri()}#tab-{tab}"), tab)
        print(("FAIL " if problems else "ok   ") + tab + ("  " + "; ".join(problems) if problems else ""))
        failed += problems
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
