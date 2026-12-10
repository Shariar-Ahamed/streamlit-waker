# Streamlit Waker (Render + cron-job.org)

A minimal 3-file Flask + Playwright Docker service designed to run on **Render Free Tier** and be triggered externally by **cron-job.org** — with **zero GitHub Actions workflows** so your GitHub account runs zero background automation.

## Files
- `main.py` — Lightweight HTTP server with `/health` and `/wake` endpoints.
- `requirements.txt` — Python dependencies (`flask`, `gunicorn`, `playwright`).
- `Dockerfile` — Slim Python container with headless Chromium (`--no-sandbox` + low-RAM args).

## Setup Guide

### 1. Push to a Private GitHub Repository
1. On GitHub, create a **Private** repository (for example, `streamlit-waker`).
2. Push this folder's files to that repository. (Notice: there is no `.github/workflows` folder.)

### 2. Deploy on Render (Free Tier)
1. Sign in to [Render](https://render.com) and click **New +** → **Web Service**.
2. Connect your **Private** `streamlit-waker` GitHub repository.
3. Choose **Environment / Language:** `Docker`.
4. Choose **Instance Type:** `Free` (`512 MB RAM`).
5. Under **Environment Variables**, add:
   - `TARGET_URL` = your live Streamlit URL (e.g. `https://your-app.streamlit.app`)
   - *(Optional)* `WAKE_TOKEN` = a secret string if you want `/wake?token=YOUR_SECRET` protected.
6. Click **Create Web Service** and wait for the build to go live (you will get a URL like `https://streamlit-waker-xxxx.onrender.com`).

### 3. Configure `cron-job.org`
Create jobs on [cron-job.org](https://cron-job.org):

1. **Keep Render Service Warm (Optional, uses ~720h/750h monthly free limit):**
   - **URL:** `https://your-render-service.onrender.com/health`
   - **Schedule:** Every **12 minutes**
   *(Keeps Render awake so `/wake` answers in under 1 second instead of hitting Render's 30–50s cold-start delay.)*

2. **Wake Streamlit App:**
   - **URL:** `https://your-render-service.onrender.com/wake` *(or `/wake?token=...` if you set `WAKE_TOKEN`)*
   - **Schedule:** Every **6 hours** (or **8 hours**)
   *(Immediately returns `202 Accepted` so cron-job.org doesn't time out, then runs headless Chromium in the background and clicks `"Yes, get this app back up!"` if needed.)*

3. Check `https://your-render-service.onrender.com/health` in your browser anytime to see `last_run_utc`, `last_result` (`already_awake` / `woke_up`), and `woken_count`.
