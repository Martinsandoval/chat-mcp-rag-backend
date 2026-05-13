import os
import threading
import uuid

from flask import request, jsonify
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma

from api import app
from database import db
from database.models import File
from utils.file_processor import SUPPORTED_EXTENSIONS, extract_text

PERSIST_DIRECTORY = "db"
_vectordb_lock = threading.Lock()


def _set(upload_id: str, **kwargs) -> None:
    """Update a File row from inside a background thread."""
    with app.app_context():
        file = db.session.get(File, upload_id)
        if file:
            for k, v in kwargs.items():
                setattr(file, k, v)
            db.session.commit()


def _process_file(upload_id: str, filename: str, file_bytes: bytes) -> None:
    try:
        _set(upload_id, status="extracting", progress=10)
        text = extract_text(file_bytes, filename)

        if not text.strip():
            _set(upload_id, status="error", progress=0, error="No text could be extracted")
            return

        _set(upload_id, status="chunking", progress=40)
        splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=100)
        chunks = splitter.split_text(text)

        _set(upload_id, status="indexing", progress=60)
        embedding = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
        metadatas = [{"source": filename, "chunk": i} for i in range(len(chunks))]

        with _vectordb_lock:
            vectordb = Chroma(persist_directory=PERSIST_DIRECTORY, embedding_function=embedding)
            vectordb.add_texts(chunks, metadatas=metadatas)
            vectordb.persist()

        _set(upload_id, status="completed", progress=100, chunks_indexed=len(chunks))
    except Exception as e:
        _set(upload_id, status="error", progress=0, error=str(e))


@app.route("/upload", methods=["POST"])
def upload_files():
    files = request.files.getlist("files")
    if not files or all(f.filename == "" for f in files):
        return jsonify({"error": "No files provided"}), 400

    queued = []

    for file in files:
        filename = file.filename
        ext = os.path.splitext(filename)[1].lower()

        if ext not in SUPPORTED_EXTENSIONS:
            queued.append({
                "filename": filename,
                "status": "error",
                "progress": 0,
                "error": f"Unsupported type '{ext}'. Allowed: {sorted(SUPPORTED_EXTENSIONS)}",
            })
            continue

        upload_id = str(uuid.uuid4())
        file_bytes = file.read()

        record = File(
            id=upload_id,
            filename=filename,
            mime_type=file.content_type or "application/octet-stream",
            size_bytes=len(file_bytes),
        )
        db.session.add(record)
        db.session.commit()

        threading.Thread(
            target=_process_file,
            args=(upload_id, filename, file_bytes),
            daemon=True,
        ).start()

        queued.append({"id": upload_id, "filename": filename, "status": "queued", "progress": 0})

    return jsonify({"queued": queued}), 202


@app.route("/upload/status", methods=["GET"])
def upload_status():
    files = File.query.order_by(File.uploaded_at.desc()).all()
    return jsonify({"files": [f.to_dict() for f in files]})


@app.route("/upload/<file_id>", methods=["DELETE"])
def delete_file(file_id: str):
    file = db.session.get(File, file_id)
    if not file:
        return jsonify({"error": "File not found"}), 404
    db.session.delete(file)
    db.session.commit()
    return jsonify({"deleted": file_id})
