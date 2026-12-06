FROM python:3.11.18-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --no-deps -r requirements.lock

COPY src ./src
COPY tests ./tests
COPY pytest.ini ./

# Default: run the full 50-account / 2-year simulation (+ ungated baseline), writes ./reports
CMD ["python", "-m", "pms"]
