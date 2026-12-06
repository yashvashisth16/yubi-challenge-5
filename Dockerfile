FROM python:3.13.5-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock

COPY src ./src
COPY tests ./tests
COPY pytest.ini ./

# Default: run the full 50-account / 2-year simulation (+ ungated baseline), writes ./reports
CMD ["python", "-m", "pms"]
