# Official Playwright Python image includes Chromium and all OS dependencies pre-installed
FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

# Install Python dependencies
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# Copy application source and startup scripts
COPY app /app/app
COPY scripts /app/scripts

# Create mount points for persistent session state, logs, print queue, and LAN TLS certificates
RUN mkdir -p /app/session/diagnostics /app/certs /app/logs /app/print_queue

EXPOSE 8443

CMD ["python", "scripts/entrypoint.py"]
