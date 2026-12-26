"""Split Playwright E2E workflows covering 12 independent console & customer chat behaviors."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest
from playwright.sync_api import sync_playwright

from backend.agent.agent import Agent
from backend.config import config
from backend.db import init_db, reset_db_handle, upsert_ndr, upsert_shipment_from_ndr
from backend.eval.fake_tms import FakeTms
from backend.time_utils import ist_ymd, valid_reattempt_dates


def _free_port(preferred: int | None = None) -> int:
    if preferred is not None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", preferred))
                return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _launch_browser(p):
    try:
        return p.chromium.launch(headless=True)
    except Exception:
        try:
            return p.chromium.launch(channel="chrome", headless=True)
        except Exception as err:
            pytest.skip(f"Playwright Chromium/Chrome unavailable: {err}")


def _auth_context(browser, base: str, token: str):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.add_init_script(f"sessionStorage.setItem('dellivery_ops_token_v1', {token!r});")
    return ctx, page


@pytest.fixture(scope="module")
def live_ui_stack(tmp_path_factory):
    root = Path(__file__).resolve().parents[2]
    if not (root / ".next" / "BUILD_ID").exists():
        pytest.skip("Next.js production build (.next/BUILD_ID) missing; run `npm run build` first")

    tmp_dir = tmp_path_factory.mktemp("pw13-ui")
    db_file = str(tmp_dir / "pw13.db")
    backend_port = _free_port(8000)
    frontend_port = _free_port()

    prev_db, prev_url, prev_prov = config.db_path, config.db_url, config.llm_provider
    config.db_path = db_file
    config.db_url = f"file:{db_file}"
    config.llm_provider = "local"
    reset_db_handle()
    init_db(db_file)

    fake = FakeTms()
    agent = Agent(client_factory=lambda _k: fake, db_path=db_file)
    seeded: dict[str, dict] = {}
    valid_day = valid_reattempt_dates(ist_ymd())[0]

    async def seed():
        for idx in range(55):
            awb = f"AWB-PW-{idx:03d}"
            brand = "Wakefit" if idx % 2 == 0 else "Noise"
            lang = ["en", "hi", "ta", "hinglish"][idx % 4]
            reason = ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "FUTURE_DELIVERY_REQUESTED"][idx % 4]
            ndr = {
                "ndr_id": f"NDR-{awb}",
                "awb": awb,
                "brand": brand,
                "reason_code": reason,
                "courier_remark": f"Remark {idx}",
                "attempt_no": 1,
                "payment_mode": "COD",
                "cod_amount": 599 + idx,
                "customer": {"name": f"Customer{idx} Fullname", "phone": f"981111{idx:04d}", "preferred_language": lang},
                "address": {"line1": f"Flat {100+idx}, Residency Rd", "city": "Bengaluru", "pincode": "560001"},
                "items": [{"name": "Item", "qty": 1}],
            }
            upsert_shipment_from_ndr(ndr)
            upsert_ndr(ndr)
            s = await agent.start_conversation(awb=awb, tms_key="pw-tms", ndr=ndr, source="api")
            cid = s["conversation"]["id"]
            if idx == 1:
                await agent.handle_customer_message(conversation_id=cid, text="STOP")
            elif idx == 2:
                await agent.handle_customer_message(conversation_id=cid, text=f"{valid_day} morning")
                await agent.handle_customer_message(conversation_id=cid, text="Yes")
            seeded[awb] = {"id": cid, "phone": f"981111{idx:04d}"}

    asyncio.run(seed())
    reset_db_handle()
    config.db_path, config.db_url, config.llm_provider = prev_db, prev_url, prev_prov

    env = {
        **os.environ,
        "DATABASE_URL": f"file:{db_file}",
        "LLM_PROVIDER": "local",
        "DISABLE_BACKGROUND_JOBS": "1",
        "EVAL_HOOKS_ENABLED": "1",
        "OPS_API_TOKEN": "pw-ops-token",
        "SESSION_SECRET": "pw-session-secret",
        "BACKEND_PORT": str(backend_port),
        "PORT": str(frontend_port),
        "BACKEND_URL": f"http://127.0.0.1:{backend_port}",
    }

    be = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(backend_port), "--log-level", "warning"],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    fe = subprocess.Popen(
        ["npx", "next", "start" if backend_port == 8000 else "dev", "-p", str(frontend_port), "-H", "127.0.0.1"],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        for url in (f"http://127.0.0.1:{backend_port}/api/health", f"http://127.0.0.1:{frontend_port}/console"):
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                try:
                    if httpx.get(url, timeout=2.0).status_code == 200:
                        break
                except Exception:
                    time.sleep(0.25)
            else:
                pytest.fail(f"Timed out waiting for {url}")
        yield {"base_url": f"http://127.0.0.1:{frontend_port}", "token": "pw-ops-token", "seeded": seeded}
    finally:
        fe.terminate()
        be.terminate()
        fe.wait(timeout=10)
        be.wait(timeout=10)


@pytest.fixture(scope="module")
def pw_browser():
    with sync_playwright() as p:
        b = _launch_browser(p)
        yield b
        b.close()


def test_ui_authentication_and_token_flow(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    ctx = pw_browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(f"{base}/console", wait_until="domcontentloaded")
        page.locator('.notice.error[role="alert"]').wait_for(timeout=8000)

        page.locator("button.profile-trigger").click()
        page.locator("#ops-token-input").fill(token)
        page.get_by_role("button", name="Save").click()
        page.keyboard.press("Escape")
        with page.expect_response(lambda r: "/api/conversations" in r.url and r.status == 200):
            page.get_by_role("button", name="Refresh").click()
        page.locator("text=AWB-PW-").first.wait_for(timeout=8000)
    finally:
        ctx.close()


def test_ui_conversation_list_filters_search_and_pagination(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console", wait_until="domcontentloaded")
        page.locator("text=Page 1 / 2").wait_for(timeout=8000)

        # Next page works
        with page.expect_response(lambda r: "offset=50" in r.url and r.status == 200):
            page.get_by_role("button", name="Next", exact=True).click()
        page.locator("text=Page 2 / 2").wait_for(timeout=8000)
        page.get_by_role("button", name="Previous", exact=True).click()

        # Opted Out filter finds AWB-PW-001
        page.get_by_role("button", name="Opted Out", exact=True).click()
        page.locator("text=AWB-PW-001").first.wait_for(timeout=8000)

        # Search by AWB finds AWB-PW-002
        page.get_by_role("button", name="All", exact=True).click()
        page.locator('input[type="search"]').fill("AWB-PW-002")
        page.get_by_role("button", name="Search").click()
        page.locator("text=AWB-PW-002").first.wait_for(timeout=8000)
    finally:
        ctx.close()


def test_ui_shipment_details_and_attempt_history(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    cid = live_ui_stack["seeded"]["AWB-PW-000"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        ship_sec = page.locator('section[aria-label="Shipment Information"]')
        ship_sec.wait_for(timeout=8000)
        assert "AWB-PW-000" in ship_sec.inner_text()
        assert "560001" in ship_sec.inner_text()
        att_sec = page.locator('section[aria-label="Delivery Attempt History"]')
        assert "Remark 0" in att_sec.inner_text()
    finally:
        ctx.close()


def test_ui_conversation_timeline_and_write_ledger(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    cid = live_ui_stack["seeded"]["AWB-PW-002"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        tl_sec = page.locator('section[aria-label="TMS Action Timeline"]')
        tl_sec.wait_for(timeout=8000)
        assert "TMS write succeeded" in tl_sec.inner_text()
        wr_sec = page.locator('section[aria-label="Idempotent Write Ledger"]')
        assert "reattempt" in wr_sec.inner_text() and "success" in wr_sec.inner_text()
        assert "idem-AWB-PW-002-reattempt" in wr_sec.inner_text()
    finally:
        ctx.close()


def test_ui_human_takeover(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    cid = live_ui_stack["seeded"]["AWB-PW-004"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        assert page.locator(".composer input").is_disabled()
        with page.expect_response(lambda r: f"/api/conversations/{cid}/takeover" in r.url and r.status == 200):
            page.get_by_role("button", name="Take Over").click()
        page.get_by_role("button", name="Release to Agent").wait_for(timeout=8000)
        assert not page.locator(".composer input").is_disabled()
    finally:
        ctx.close()


def test_ui_human_message_submission(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    cid = live_ui_stack["seeded"]["AWB-PW-006"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        page.get_by_role("button", name="Take Over").click()
        page.get_by_role("button", name="Release to Agent").wait_for(timeout=8000)
        composer = page.locator(".composer input")
        composer.fill("Human ops team calling shortly")
        with page.expect_response(lambda r: f"/api/conversations/{cid}/messages" in r.url and r.status == 200):
            composer.press("Enter")
        page.locator("text=Human ops team calling shortly").wait_for(timeout=8000)
    finally:
        ctx.close()


def test_ui_release_to_automation(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    cid = live_ui_stack["seeded"]["AWB-PW-008"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        page.get_by_role("button", name="Take Over").click()
        page.get_by_role("button", name="Release to Agent").wait_for(timeout=8000)
        with page.expect_response(lambda r: f"/api/conversations/{cid}/release" in r.url and r.status == 200):
            page.get_by_role("button", name="Release to Agent").click()
        page.get_by_role("button", name="Take Over").wait_for(timeout=8000)
        assert page.locator(".composer input").is_disabled()
    finally:
        ctx.close()


def test_ui_error_and_network_recovery(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    cid = live_ui_stack["seeded"]["AWB-PW-010"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.route(f"**/api/conversations/{cid}", lambda route: route.fulfill(status=500, body='{"error":{"message":"Simulated failure"}}'))
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        page.locator('.notice.error[role="alert"]').wait_for(timeout=8000)

        page.unroute(f"**/api/conversations/{cid}")
        page.reload(wait_until="domcontentloaded")
        page.locator("text=AWB-PW-010").first.wait_for(timeout=8000)
        assert page.locator('.notice.error[role="alert"]').count() == 0
    finally:
        ctx.close()


def test_ui_pii_masking_and_audited_reveal(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    info = live_ui_stack["seeded"]["AWB-PW-012"]
    cid, phone = info["id"], info["phone"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console/conversations/{cid}", wait_until="domcontentloaded")
        page.locator("text=AWB-PW-012").first.wait_for(timeout=8000)
        assert phone not in page.inner_text("body")

        with page.expect_response(lambda r: f"/api/conversations/{cid}/reveal" in r.url and r.status == 200):
            page.get_by_role("button", name="Reveal PII").click()
        page.locator(f"text={phone}").first.wait_for(timeout=8000)
    finally:
        ctx.close()


def test_ui_mobile_and_tablet_responsive_layouts(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        for vw, vh in ((768, 1024), (390, 844)):
            page.set_viewport_size({"width": vw, "height": vh})
            page.goto(f"{base}/console", wait_until="domcontentloaded")
            page.locator(".mobile-shipment-card .awb").first.wait_for(timeout=8000)
            overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
            assert overflow is False, f"Horizontal overflow at {vw}x{vh}"
    finally:
        ctx.close()


def test_ui_keyboard_accessibility_and_skip_link(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    stop_cid = live_ui_stack["seeded"]["AWB-PW-001"]["id"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console", wait_until="domcontentloaded")
        page.locator("text=AWB-PW-").first.wait_for(timeout=8000)
        page.keyboard.press("Tab")
        assert page.evaluate("() => document.activeElement?.className") == "skip-link"

        # Customer STOP page disables composer
        tok = page.evaluate(
            """async (cid) => {
                const t = sessionStorage.getItem('dellivery_ops_token_v1');
                const r = await fetch(`/api/conversations/${cid}`, {headers: {Authorization: `Bearer ${t}`}});
                return (await r.json()).conversation.chat_token;
            }""",
            stop_cid,
        )
        page.goto(f"{base}/c/{stop_cid}?t={tok}", wait_until="domcontentloaded")
        page.locator("text=AWB-PW-001").first.wait_for(timeout=8000)
        assert page.locator(".customer-composer input").is_disabled()
    finally:
        ctx.close()


def test_ui_font_scale_and_zoom_controls(live_ui_stack, pw_browser):
    base, token = live_ui_stack["base_url"], live_ui_stack["token"]
    ctx, page = _auth_context(pw_browser, base, token)
    try:
        page.goto(f"{base}/console", wait_until="domcontentloaded")
        page.locator(".desktop-table .awb").first.wait_for(timeout=8000)
        page.get_by_role("button", name="Increase font size").click()
        page.get_by_role("button", name="Zoom in").click()
        page.get_by_role("button", name="High Contrast").click()

        state = page.evaluate("() => ({fs: document.documentElement.style.fontSize, z: document.documentElement.style.getPropertyValue('--ui-zoom'), hc: document.documentElement.dataset.contrast})")
        assert state["fs"] == "18px"
        assert state["z"] == "1.05"
        assert state["hc"] == "high"
    finally:
        ctx.close()
