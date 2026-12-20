FROM python:3.13-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[all]" && useradd --system --home /var/lib/seer seer && mkdir -p /var/lib/seer /etc/seer \
    && chown seer /var/lib/seer
USER seer
ENV SEER_CONFIG=/etc/seer/seer.yaml SEER_STORE=sqlite:////var/lib/seer/seer.db PYTHONUNBUFFERED=1
EXPOSE 8104
VOLUME ["/var/lib/seer"]
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8104/healthz')"
CMD ["seer", "serve"]
