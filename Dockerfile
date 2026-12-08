# IPOLens container. NOTE: .env is NOT copied (see .dockerignore). Pass secrets at runtime:
#   docker compose up        (uses env_file: .env from your machine, at run time only)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data HOST=0.0.0.0
WORKDIR /srv/ipolens

COPY pyproject.toml README.md ./
COPY app ./app
COPY evals ./evals
COPY sample_data ./sample_data
COPY docs ./docs
RUN pip install --no-cache-dir .

# run as a normal user, not root; /data holds the database, uploads and vector store
RUN useradd --create-home appuser && mkdir /data && chown appuser /data
USER appuser
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "app.main"]
