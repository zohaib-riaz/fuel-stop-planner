FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/app/var/db.sqlite3 \
    WARM_START=1 \
    WEB_CONCURRENCY=3

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p var && useradd --create-home app && chown -R app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/', timeout=4)"

CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py import_fuel_prices && exec gunicorn fuelplanner.wsgi --preload --workers $WEB_CONCURRENCY --timeout 40 --bind 0.0.0.0:8000 --access-logfile -"]
