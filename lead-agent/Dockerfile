FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt \
 && python -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

COPY . .

# Lead database lives here; mounted as a volume so data survives rebuilds.
VOLUME ["/app/data"]
EXPOSE 8000
CMD ["python", "-m", "leadagent", "serve", "--host", "0.0.0.0", "--port", "8000"]
