# MDT Semantic Version Controller - Dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies for cryptography and other Python packages
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libffi-dev \
    libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code and config
COPY src/ ./src/
COPY config.yaml .
COPY .env.example .

# Create data directory for SQLite database (volume persistence)
RUN mkdir -p /app/data

# Expose port for uvicorn
EXPOSE 8000

# Healthcheck
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

# Run the application
ENTRYPOINT ["uvicorn", "src.api.routes:app", "--host", "0.0.0.0", "--port", "8000"]