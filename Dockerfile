FROM node:22-bookworm-slim AS luxor
WORKDIR /app
COPY package.json ./
RUN npm install --omit=dev --no-audit --no-fund

FROM python:3.13-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr tesseract-ocr-eng libheif-examples fonts-liberation \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home formfit
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=luxor /usr/local/bin/node /usr/local/bin/node
COPY --from=luxor /app/node_modules ./node_modules
COPY formfit/ ./formfit/
COPY web/ ./web/
COPY luxor.mjs ./
USER formfit
ENV PORT=8000 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn formfit.app:app --host 0.0.0.0 --port \"$PORT\" --no-access-log"]
