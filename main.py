import gc
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone

from flask import Flask, jsonify, request
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("streamlit-waker")

app = Flask(__name__)

TARGET_URL = os.environ.get("TARGET_URL", "").strip()
WAKE_TOKEN = os.environ.get("WAKE_TOKEN", "").strip()

_wake_lock = threading.Lock()
_state_lock = threading.Lock()
_state = {
    "status": "idle",
    "last_run_utc": None,
    "last_result": None,
    "last_error": None,
    "total_runs": 0,
    "woken_count": 0,
}

LOW_RAM_CHROMIUM_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--no-zygote",
    "--disable-extensions",
    "--mute-audio",
    "--no-first-run",
    "--renderer-process-limit=1",
    "--js-flags=--max-old-space-size=256",
]

WAKE_BUTTON_PATTERN = re.compile(r"yes,\s*get this app back up|get this app back up|wake\s*app", re.I)


def _update_state(**kwargs):
    with _state_lock:
        _state.update(kwargs)


def _is_streamlit_app_ready(page) -> bool:
    """Return True if the live Streamlit app container is visible (directly or in a frame)."""
    for target in [page, *page.frames]:
        try:
            app_root = target.locator('[data-testid="stAppViewContainer"], [data-testid="stApp"]')
            if app_root.count() > 0 and app_root.first.is_visible():
                return True
        except Exception:
            continue
    return False


def _find_and_click_wake_button(page) -> bool:
    """Search top-level page and nested frames for Streamlit's wake-up button."""
    for target in [page, *page.frames]:
        try:
            btn = target.get_by_role("button", name=WAKE_BUTTON_PATTERN)
            if btn.count() > 0 and btn.first.is_visible():
                btn.first.click(timeout=10000)
                return True
        except Exception:
            continue
    return False


def _wake_target(url: str):
    if not _wake_lock.acquire(blocking=False):
        logger.info("Wake task already in progress; skipping duplicate trigger.")
        return

    _update_state(
        status="running",
        last_run_utc=datetime.now(timezone.utc).isoformat(),
        last_error=None,
    )

    browser = None
    context = None
    page = None

    try:
        logger.info("Launching headless Chromium for target: %s", url)
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True, args=LOW_RAM_CHROMIUM_ARGS)
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                page = context.new_page()

                # Drop heavy fonts/media to keep memory minimal on 512 MB containers
                page.route(
                    "**/*",
                    lambda route: route.abort()
                    if route.request.resource_type in ("media", "font")
                    else route.continue_(),
                )

                page.goto(url, wait_until="domcontentloaded", timeout=45000)

                # Poll up to 24s: handle delayed sleep wall or quick exit if already live
                woke = False
                for _ in range(12):
                    if _find_and_click_wake_button(page):
                        woke = True
                        break
                    if _is_streamlit_app_ready(page):
                        time.sleep(2)
                        break
                    time.sleep(2)

                if woke:
                    logger.info("Sleep screen detected — clicked wake button; waiting for app boot.")
                    for _ in range(20):
                        if _is_streamlit_app_ready(page):
                            time.sleep(2)
                            break
                        time.sleep(2)
                    result = "woke_up"
                    with _state_lock:
                        _state["woken_count"] += 1
                else:
                    logger.info("App is already active (no wake button shown).")
                    result = "already_awake"

                with _state_lock:
                    _state["total_runs"] += 1
                _update_state(status="idle", last_result=result, last_error=None)
            finally:
                for obj in (page, context, browser):
                    if obj is not None:
                        try:
                            obj.close()
                        except Exception:
                            pass

    except PlaywrightTimeoutError as exc:
        logger.warning("Timed out visiting target URL: %s", exc)
        with _state_lock:
            _state["total_runs"] += 1
        _update_state(status="idle", last_result="timeout", last_error=str(exc))

    except Exception as exc:
        logger.exception("Unexpected error during wake task.")
        with _state_lock:
            _state["total_runs"] += 1
        _update_state(status="idle", last_result="error", last_error=str(exc))

    finally:
        gc.collect()
        _wake_lock.release()
        logger.info("Browser closed and memory reclaimed.")


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    with _state_lock:
        snapshot = dict(_state)
    return jsonify(
        {
            "service": "streamlit-waker",
            "ok": True,
            "target_configured": bool(TARGET_URL),
            **snapshot,
        }
    ), 200


@app.route("/wake", methods=["GET", "POST"])
def wake():
    if WAKE_TOKEN:
        provided = request.args.get("token") or request.headers.get("X-Wake-Token", "")
        if provided != WAKE_TOKEN:
            return jsonify({"ok": False, "error": "Invalid or missing token"}), 401

    if not TARGET_URL:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "TARGET_URL environment variable is not set.",
                }
            ),
            400,
        )

    if _wake_lock.locked():
        return jsonify({"ok": True, "status": "already_running"}), 200

    worker = threading.Thread(target=_wake_target, args=(TARGET_URL,), daemon=True)
    worker.start()
    return jsonify({"ok": True, "status": "started"}), 202


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
