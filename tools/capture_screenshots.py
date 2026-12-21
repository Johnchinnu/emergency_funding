"""Regenerate the README's verification screenshots by driving the real dashboard in a browser.

Runs the "How to verify" steps against fresh temporary databases and saves one screenshot per step to
docs/screenshots/verify/: steps 1-4 run the real commands and render their actual output as a terminal
image; steps 5-11 drive the real dashboard. Your own data/bridge.db is not touched.

Dev-only tool (not a runtime dependency):
    pip install playwright==1.66.1
    python tools/capture_screenshots.py            # uses installed Microsoft Edge
    python tools/capture_screenshots.py --browser chrome
"""
from __future__ import annotations

import argparse
import html
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

from bridge_mcp.reset import reset
from bridge_mcp.webui.app import make_server

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots" / "verify"
UTIL = "fund-bridge-util"


def shot(page: Page, name: str) -> None:
    page.wait_for_timeout(350)  # let entry animations settle
    page.screenshot(path=OUT / f"{name}.png")
    print("saved", name)


def clear_toasts(page: Page) -> None:
    page.locator(".toast").evaluate_all("ts => ts.forEach(t => t.remove())")


def sign_in(page: Page, name: str) -> None:
    if page.locator("#app").is_visible():
        page.click("#switch")
    page.locator(".profile", has_text=name).click()
    expect(page.locator("#me-name")).to_have_text(name)
    page.locator(".toast").evaluate_all("ts => ts.forEach(t => t.remove())")


def scroll_to_funds(page: Page) -> None:
    page.evaluate("() => { const el = document.querySelector('#funds'); "
                  "window.scrollTo(0, el.getBoundingClientRect().top + scrollY - 120); }")


def new_request(page: Page, amount: str, participant: str, purpose: str) -> None:
    page.click("#quick [data-act=new]")
    form = page.locator("#new-form")
    form.locator("input[name=amount]").fill(amount)
    form.locator("select[name=participant_id]").select_option(participant)
    form.locator("select[name=fund_id]").select_option(UTIL)
    form.locator("textarea[name=purpose]").fill(purpose)
    return form


def run(browser_channel: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "bridge.db"
        reset(db_path)
        server = make_server(db_path, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel=browser_channel)
                page = browser.new_page(viewport={"width": 1280, "height": 820}, device_scale_factor=1.5)
                page.goto(url)
                expect(page.locator(".profile").first).to_be_visible()
                shot(page, "05a-sign-in")

                # Step 5: case worker creates two $300 requests on the $500 utility fund
                sign_in(page, "Casey Worker")
                form = new_request(page, "300", "par-bridge-002", "Electricity bill, disconnection notice received")
                shot(page, "05b-new-request-form")
                form.locator("button[type=submit]").click()
                expect(page.locator(".toast", has_text="Request submitted")).to_be_visible()
                new_request(page, "300", "par-bridge-003", "Gas bill for heating, past due")
                page.locator("#new-form button[type=submit]").click()
                expect(page.locator(".badge.pending")).to_have_count(2)
                page.locator(".toast").evaluate_all("ts => ts.forEach(t => t.remove())")
                scroll_to_funds(page)
                shot(page, "05c-two-pending-no-money-reserved")

                # Step 6: manager approves one -> $300 reserved, $200 available
                sign_in(page, "Morgan Manager")
                scroll_to_funds(page)
                page.locator(".req [data-act=approve]").first.click()
                shot(page, "06a-approve-dialog")
                page.click("#dec-go")
                expect(page.locator(".toast", has_text="Approved")).to_be_visible()
                shot(page, "06b-approved-300-reserved")

                # Step 7: second approval is refused, nothing changes
                clear_toasts(page)
                page.locator(".req [data-act=approve]").first.click()
                page.click("#dec-go")
                expect(page.locator(".toast.err", has_text="Not enough left")).to_be_visible()
                shot(page, "07-insufficient-funds-refused")

                # Step 8: finance pays -> committed moves to paid, available unchanged
                sign_in(page, "Finley Finance")
                scroll_to_funds(page)
                page.locator(".req [data-act=pay]").first.click()
                page.click("#dec-go")
                expect(page.locator(".toast", has_text="Payment recorded")).to_be_visible()
                shot(page, "08-paid-available-unchanged")

                # Step 9: request timeline
                page.locator(".toast").evaluate_all("ts => ts.forEach(t => t.remove())")
                page.locator(".pill[data-f=paid]").click()
                page.locator(".req").first.click()
                expect(page.locator(".timeline li")).to_have_count(3)
                shot(page, "09-timeline")
                page.keyboard.press("Escape")

                # Step 10: another nonprofit sees none of Community Bridge's data
                sign_in(page, "Parker Programs")
                scroll_to_funds(page)
                expect(page.locator(".req")).to_have_count(0)
                shot(page, "10-harbor-aid-isolation")

                # Step 11: case worker has no approve/pay actions
                sign_in(page, "Casey Worker")
                scroll_to_funds(page)
                expect(page.locator(".req [data-act]")).to_have_count(0)
                shot(page, "11-case-worker-no-approve-buttons")

                browser.close()
        finally:
            server.shutdown()
            server.server_close()


TERMINAL_CSS = """
body{margin:0;background:#eef1f7;font-family:Consolas,'Cascadia Mono',monospace}
.win{margin:24px;border-radius:14px;overflow:hidden;box-shadow:0 12px 40px rgba(0,0,0,.25);background:#0f1424;width:1000px}
.bar{background:#1c2237;padding:10px 14px;display:flex;gap:8px;align-items:center;color:#8a93ad;font:13px 'Segoe UI',sans-serif}
.dot{width:12px;height:12px;border-radius:50%}
pre{margin:0;padding:18px 22px;color:#d7dcea;font-size:14px;line-height:1.5;white-space:pre-wrap}
.cmd{color:#19C39C}.ok{color:#7ee2b8;font-weight:bold}.err{color:#ff8a80;font-weight:bold}.dim{color:#6f7891}
"""


def run_cli(args: list[str], env: dict[str, str]) -> str:
    result = subprocess.run(
        [sys.executable, *args], cwd=ROOT, env={**os.environ, **env},
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
    return (result.stdout + result.stderr).replace(str(ROOT), "<repo>")


def terminal_shot(page: Page, name: str, command: str, output: str, highlight: list[str]) -> None:
    body = html.escape(output.rstrip())
    for word in highlight:
        cls = "err" if word in ("UNAUTHENTICATED", "INVALID_TRANSITION") else "ok"
        body = body.replace(html.escape(word), f'<span class="{cls}">{html.escape(word)}</span>')
    page.set_content(
        f"<style>{TERMINAL_CSS}</style><div class='win'><div class='bar'>"
        "<span class='dot' style='background:#ff5f57'></span><span class='dot' style='background:#febc2e'></span>"
        f"<span class='dot' style='background:#28c840'></span>&nbsp; PowerShell</div>"
        f"<pre><span class='cmd'>PS&gt; {html.escape(command)}</span>\n{body}</pre></div>"
    )
    page.locator(".win").screenshot(path=OUT / f"{name}.png")
    print("saved", name)


def capture_cli(browser_channel: str) -> None:
    """Steps 1-4: run the real commands against a temporary database and render their output."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {"BRIDGE_DB_PATH": str(Path(tmp) / "bridge.db")}
        reset_out = run_cli(["-m", "bridge_mcp.reset"], env).replace(tmp, "<temp>")
        tests_out = run_cli(["-m", "pytest", "-q", "-p", "no:cacheprovider"], env)
        demo_out = run_cli(["examples/demo_client.py"], env)
        ident_out = "\n".join(l for l in run_cli(["examples/check_identity.py"], env).splitlines() if "->" in l)

    demo_lines = demo_out.splitlines()
    tools = demo_lines[: demo_lines.index("") if "" in demo_lines else 11]
    tail = demo_lines[demo_lines.index(next(l for l in demo_lines if "Payment retry" in l)):]
    demo_short = "\n".join(tools + ["", "   … steps 2-6: whoami, fund before, create, approve, pay …", ""] + tail)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=browser_channel)
        page = browser.new_page(device_scale_factor=1.5)
        terminal_shot(page, "01-reset", "python -m bridge_mcp.reset", reset_out, ["Database reset with seed data"])
        terminal_shot(page, "02-tests", "python -m pytest -q", tests_out, [l for l in tests_out.splitlines() if "passed" in l][:1])
        terminal_shot(page, "03-demo", "python examples/demo_client.py", demo_short,
                      ["INVALID_TRANSITION", '"paid": "300.00"', '"committed": "0.00"', '"available": "9700.00"'])
        terminal_shot(page, "04-identity", "python examples/check_identity.py", ident_out, ["UNAUTHENTICATED"])
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--browser", default="msedge", help="installed browser channel: msedge or chrome")
    channel = parser.parse_args().browser
    capture_cli(channel)
    run(channel)
