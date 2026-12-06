FROM python:3.12-slim

WORKDIR /app

# Install Python dependencies from pyproject.toml
COPY pyproject.toml .
RUN pip install --no-cache-dir .

# Copy application code
COPY config.py server.py auth_google.py ./
COPY guards/ guards/
COPY gcal/ gcal/

EXPOSE 8000

CMD ["python", "server.py"]