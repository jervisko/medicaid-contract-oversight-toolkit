# Putting the "try it yourself" demo online

Live at https://medicaid-oversight-demo.onrender.com (Render, free plan).

The web app (`oversight/web/`) lets anyone click through the whole workflow on fictional data:
approve a contract requirement, accept a vendor report, run the pre-payment checks, decide a payment,
send in a wrong invoice, and verify the activity log. Each visitor gets a private copy of the sample
data, which is deleted after 24 hours. Nothing real is stored and no API key is needed.

## Option A: Render (recommended, free)

1. Sign in at render.com with your GitHub account.
2. Choose **New → Blueprint**, pick the `medicaid-contract-oversight-toolkit` repository, and confirm.
   Render reads `render.yaml`, builds the `Dockerfile`, and gives you an address like
   `https://medicaid-oversight-demo.onrender.com`.
3. Every push to `main` redeploys automatically.

On the free plan the app goes to sleep after about 15 minutes without visitors; the next visitor waits
about a minute while it wakes up. Upgrading the instance removes the wait.

## Option B: Hugging Face Spaces (free)

1. Create a new Space at huggingface.co: choose **Docker** as the SDK and the blank template.
2. Upload or push this repository's files to the Space.
3. In the Space's own README, the settings block at the top needs `sdk: docker` and `app_port: 7860`.

## Run it on your own computer

```bash
pip install -e ".[web]"
flask --app oversight.web run          # then open http://127.0.0.1:5000
```

## Settings

| Variable | Purpose |
|---|---|
| `PORT` | Port to listen on (set by the host; defaults to 7860 in the Docker image) |
| `SECRET_KEY` | Signs visitor cookies; Render generates one. Without it a random key is used per start |
| `SECURE_COOKIES` | `1` when served over HTTPS |
| `SANDBOX_DIR` | Where visitor copies of the sample data are kept (default: the system temp folder) |
