import os

# Single worker is required: ChromaDB uses a file-level lock and the
# upload background threads share an in-process threading.Lock.
# Scale vertically (more threads) rather than horizontally (more workers)
# until the vector store is migrated to a network-accessible backend.
workers = 1
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
bind = f"0.0.0.0:{os.environ.get('PORT', '5000')}"
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info")
