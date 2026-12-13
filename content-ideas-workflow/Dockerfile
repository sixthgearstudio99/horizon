# Webhook server image: docker build -t content-machine . && docker run --env-file .env -p 8080:8080 content-machine
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOG_FORMAT=json
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY content_ideas ./content_ideas
COPY templates ./templates
COPY assets ./assets
COPY music ./music
COPY config.toml .
RUN useradd --create-home app && mkdir -p data output && chown -R app /app
USER app
VOLUME ["/app/data", "/app/output"]
EXPOSE 8080
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')"
CMD ["python", "-m", "content_ideas", "serve", "--port", "8080"]
