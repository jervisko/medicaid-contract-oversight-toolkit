# Hosted demo: the "try it yourself" web app on fictional sample data.
# Works on Render (render.yaml) and Hugging Face Spaces (Docker); the host sets PORT.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860 SANDBOX_DIR=/tmp/sandboxes
RUN useradd --create-home --uid 1000 app
WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY oversight ./oversight
COPY config ./config
COPY sample_data ./sample_data
RUN pip install --no-cache-dir -e ".[web]"

USER app
EXPOSE 7860
# One worker keeps sessions and sandboxes on one machine; threads handle concurrent visitors.
CMD gunicorn --bind 0.0.0.0:${PORT} --workers 1 --threads 8 --timeout 60 "oversight.web:create_app()"
