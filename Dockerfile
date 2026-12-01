# TigBot 2.0 development image; GPL-3.0, see LICENSE.
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TIGBOT_DATA_DIR=/data

WORKDIR /app
COPY requirements.txt requirements-ai.txt ./
ARG INSTALL_AI=false
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.txt \
    && case "$INSTALL_AI" in \
         true) python -m pip install --no-cache-dir --require-hashes -r requirements-ai.txt ;; \
         false) ;; \
         *) echo 'INSTALL_AI must be true or false' >&2; exit 1 ;; \
       esac \
    && groupadd --gid 10001 tigbot \
    && useradd --uid 10001 --gid tigbot --no-create-home --home-dir /data tigbot \
    && mkdir /data \
    && chown tigbot:tigbot /data

# Only active runtime modules enter the image. Legacy helpers stay out.
COPY ["TigBot 0_4/TigBot_run.py", "TigBot 0_4/TigBot_main.py", "TigBot 0_4/TigBot_config.py", "TigBot 0_4/TigBot_storage.py", "TigBot 0_4/TigBot_ai.py", "/app/TigBot 0_4/"]
COPY LICENSE ATTRIBUTION.md README.md ./
USER 10001:10001
CMD ["python", "TigBot 0_4/TigBot_run.py"]
