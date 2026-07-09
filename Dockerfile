FROM python:3.11-slim

# Build-time metadata
LABEL maintainer="LGU+ IPTV Platform Team" \
      description="VDG Agent — Virtual Data Generator (Streamlit Web UI)"

WORKDIR /app

# System deps only when needed (no extras for slim image)
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency manifests first (layer cache friendly)
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy package source and install in editable mode
COPY src/ ./src/
COPY pyproject.toml ./
RUN pip install --no-cache-dir -e .

# Copy application files
COPY app.py ./
COPY .streamlit/ ./.streamlit/
COPY examples/ ./examples/

# Output volume mount point
RUN mkdir -p /app/out

# Streamlit runs on 8501 by default
EXPOSE 8501

# Health-check via the built-in Streamlit health endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8501/_stcore/health || exit 1

CMD ["streamlit", "run", "app.py", \
     "--server.port=8501", \
     "--server.address=0.0.0.0", \
     "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
