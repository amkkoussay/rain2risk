FROM python:3.13-slim

WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY params.json ./

# The GIS disk cache lives under data/cache; make it writable for the
# non-root user. Missing layers still report as unavailable, never guessed.
RUN mkdir -p data/cache && useradd --create-home rain2risk \
    && chown -R rain2risk:rain2risk /app
USER rain2risk

ENV APP_HOST=0.0.0.0 APP_PORT=8000
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"

CMD ["python", "backend/main.py"]
