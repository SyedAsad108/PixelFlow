FROM python:3.12-alpine@sha256:bc21b0346f531d55bcf3759f1f03df668fa0f0ba6bb1f5fa50f395f9dd680ea7 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AWS_EC2_METADATA_DISABLED=true

WORKDIR /app
FROM base AS dependencies
# Patch the base image's installer before using it to install the worker lock.
RUN echo 'pip==26.3.1 --hash=sha256:5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb' > /tmp/installer.txt \
    && python -m pip install --disable-pip-version-check --no-compile --no-cache-dir --only-binary=:all: --require-hashes -r /tmp/installer.txt \
    && rm /tmp/installer.txt
COPY requirements.lock ./worker/
RUN python -m pip install --target=/packages --disable-pip-version-check --no-compile --no-cache-dir --only-binary=:all: --require-hashes -r worker/requirements.lock \
    && PYTHONPATH=/packages python -m pip check

FROM base AS runtime
# No installer or bundled installer wheel is needed by a read-only worker.
RUN python -m pip uninstall -y pip && rm /usr/local/lib/python3.12/ensurepip/_bundled/pip-*.whl
COPY --from=dependencies /packages/ /usr/local/lib/python3.12/site-packages/
RUN python -c "import boto3, importlib.util; from PIL import features; assert features.check('webp') and importlib.util.find_spec('pip') is None"

COPY *.py ./worker/
ARG REVISION=local
LABEL org.opencontainers.image.revision=$REVISION
USER 10001:10001
STOPSIGNAL SIGTERM
ENTRYPOINT ["python", "-m", "worker.worker"]
