FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 autopilot \
    && mkdir -p /app/.data \
    && chown -R autopilot:autopilot /app

USER autopilot

EXPOSE 8010

HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8010/health', timeout=3)"

CMD ["uvicorn", "autopilot.main:app", "--host", "0.0.0.0", "--port", "8010"]
