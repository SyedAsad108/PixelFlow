FROM python:3.12-alpine@sha256:bc21b0346f531d55bcf3759f1f03df668fa0f0ba6bb1f5fa50f395f9dd680ea7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AWS_EC2_METADATA_DISABLED=true

WORKDIR /app
COPY requirements.lock ./worker/
RUN python -m pip install --disable-pip-version-check --no-compile --no-cache-dir --only-binary=:all: --require-hashes -r worker/requirements.lock \
    && python -m pip check \
    && python -c "from PIL import features; assert features.check('webp')"

COPY *.py ./worker/
ARG REVISION=local
LABEL org.opencontainers.image.revision=$REVISION
USER 10001:10001
STOPSIGNAL SIGTERM
ENTRYPOINT ["python", "-m", "worker.worker"]
