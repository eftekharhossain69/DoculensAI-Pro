# NOTE: written for Render/Railway but not yet built or tested. Build it once locally or on the host and check /health.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd tesseract-ocr-ben tesseract-ocr-hin \
      tesseract-ocr-ara tesseract-ocr-fra tesseract-ocr-spa \
      fonts-dejavu-core fonts-noto-core libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
