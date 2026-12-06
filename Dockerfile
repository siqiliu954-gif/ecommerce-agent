FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.docker.txt ./
RUN python -m pip install --no-cache-dir torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir -r requirements.docker.txt \
    && python -m pip check

COPY agent_api.py agent_web.py ./
COPY scripts/ ./scripts/
COPY knowledge/ ./knowledge/
RUN useradd --uid 10001 --create-home agent \
    && mkdir -p /app/data/agent_sessions /app/reports /app/models \
    && chown -R agent:agent /app
USER agent
CMD ["python", "-m", "uvicorn", "agent_api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
