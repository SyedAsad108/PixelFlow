FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AWS_EC2_METADATA_DISABLED=true

WORKDIR /app
COPY requirements.txt ./worker/
RUN apk upgrade --no-cache \
    && python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: -r worker/requirements.txt \
    && python -m pip check \
    && python -c "from PIL import features; assert features.check('webp')"

COPY *.py ./worker/
USER 10001:10001
STOPSIGNAL SIGTERM
ENTRYPOINT ["python", "-m", "worker.worker"]
