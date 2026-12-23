# Build the web page
FROM node:24-slim AS page
WORKDIR /page
COPY frontend/package.json frontend/package-lock.json ./
# certs/ is empty unless antivirus or a company proxy re-signs HTTPS (see the README)
COPY certs/ /certs/
RUN cat /certs/*.crt > /certs/all.pem 2>/dev/null; NODE_EXTRA_CA_CERTS=/certs/all.pem npm ci
COPY frontend/ ./
RUN npm run build

# The app: the converter and the kit maker, which also serve their pages.
# Python 3.13 because the kit maker's audio packages need it.
FROM python:3.13-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY certs/ /usr/local/share/ca-certificates/
RUN update-ca-certificates
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt PIP_NO_CACHE_DIR=1
# The largest part by far, so it has its own layer and is only downloaded once
RUN pip install torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cu128
WORKDIR /app/bandlab-kit
COPY backend/requirements.txt /app/backend/
COPY bandlab-kit/requirements.txt ./
# One audio package has to be compiled, so the compiler is only here for this step
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libc6-dev \
    && pip install -r requirements.txt \
    && apt-get purge -y --auto-remove gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*
COPY backend/ /app/backend/
COPY bandlab-kit/ ./
COPY --from=page /page/dist /app/frontend/dist

# Run as an ordinary user that can only write to these folders
RUN useradd --system app \
    && mkdir -p /app/backend/downloads jobs models \
    && chown app /app/backend/downloads jobs models
USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp NUMBA_CACHE_DIR=/tmp/numba
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4)"]
# One worker only: jobs are kept in memory
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "3"]
