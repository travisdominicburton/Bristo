# Build the web page
FROM node:24-slim AS page
WORKDIR /page
COPY frontend/package.json frontend/package-lock.json ./
# certs/ is empty unless antivirus or a company proxy re-signs HTTPS (see the README)
COPY certs/ /certs/
RUN cat /certs/*.crt > /certs/all.pem 2>/dev/null; NODE_EXTRA_CA_CERTS=/certs/all.pem npm ci
COPY frontend/ ./
RUN npm run build

# The app: the API, which also serves the page
FROM python:3.14-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY certs/ /usr/local/share/ca-certificates/
RUN update-ca-certificates
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN PIP_CERT=/etc/ssl/certs/ca-certificates.crt pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=page /page/dist /app/frontend/dist

# Run as an ordinary user that can only write to the downloads folder
RUN useradd --system app && mkdir downloads && chown app downloads
USER app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=4)"]
# One worker only: jobs are kept in memory
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "3"]
