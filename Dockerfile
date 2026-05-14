FROM python:3.12-slim

# System deps for pytesseract + psycopg2
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libpq-dev \
    gcc \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download the embedding model so first-request latency is not huge
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

COPY . .

# ChromaDB persistence directory (mount a volume here in production)
RUN mkdir -p /app/db

EXPOSE 5000

CMD ["gunicorn", "app:app", "-c", "gunicorn.conf.py"]
