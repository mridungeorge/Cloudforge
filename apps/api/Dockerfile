# CloudForge API (brief section 3: API and worker on Railway). Build from the repository root:
#   docker build -f apps/api/Dockerfile -t cloudforge-api .
# Export validation starts the toolchain sandbox with `docker run` and bind mounts, so it needs a
# host with its own Docker daemon. Railway services have none: there the export step reports that
# validation could not run (DECISIONS.md 202). On the Google Cloud VM (deploy/gcp) the API uses
# the host's Docker through its socket, and shares only its TMPDIR with the host.
FROM docker:29.10.2-cli AS docker-cli

FROM python:3.12.12-slim-bookworm
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
WORKDIR /app
COPY pyproject.toml ./
COPY apps/api apps/api
RUN pip install --no-cache-dir .
COPY packages/catalog packages/catalog
COPY config config
COPY prompts prompts
COPY packages/templates packages/templates
COPY sandbox/pipeline.sh sandbox/ai_pipeline.sh sandbox/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000
RUN useradd --uid 10001 --no-create-home api
USER 10001
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn cloudforge.main:app --app-dir apps/api --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
