FROM python:3.12-slim

WORKDIR /app

# Install Python dependencies from pyproject.toml
COPY servers/filebridge/pyproject.toml .
RUN pip install --no-cache-dir .

# Copy application code + registry config (P12-A + P12-B + P12-C)
COPY servers/filebridge/app.py .
COPY servers/filebridge/audiobook_edge.py .
COPY servers/filebridge/registry.py .
COPY servers/filebridge/tokens.py .
COPY servers/filebridge/fileops.py .
COPY servers/filebridge/publish_engine.py .
COPY servers/filebridge/mcp_face.py .
COPY servers/filebridge/filebridge.yaml .
# Shared owner-scoped workflow and Matrix client.  These are copied, not
# mounted: Filebridge must not gain access to Matrix job directories.
COPY servers/media/audiobook_pipeline_client.py .
COPY servers/media/audiobook_service.py .
COPY servers/media/audiobook_workflow.py .

EXPOSE 8000

# python:3.12-slim has no curl — healthcheck via urllib.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["python", "app.py"]
