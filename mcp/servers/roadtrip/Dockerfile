FROM python:3.12-slim

WORKDIR /app

# Install Python dependencies from pyproject.toml
COPY pyproject.toml .
RUN pip install --no-cache-dir .

# Copy application code
COPY config.py server.py cache.py usage.py metrics.py memory_client.py \
     planner.py links.py ./
COPY google/ ./google/

EXPOSE 8000

CMD ["python", "server.py"]