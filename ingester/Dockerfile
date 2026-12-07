FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ingest.py .

ENV PYTHONUNBUFFERED=1
USER nobody

# Healthy while the last successful run is younger than two intervals.
HEALTHCHECK --interval=5m --start-period=10m CMD python -c "import os, time; \
limit = 2 * 60 * int(os.environ.get('INTERVAL_MINUTES', '60')); \
raise SystemExit(time.time() - os.path.getmtime('/tmp/heartbeat') > limit)"

CMD ["python", "ingest.py"]
