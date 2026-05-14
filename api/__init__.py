import os

from dotenv import load_dotenv
from flask import Flask, jsonify
from flask_cors import CORS

from database import db

load_dotenv()

app = Flask(__name__)

_frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:3000")
CORS(app, origins=[_frontend_url])

_db_url = os.environ.get("DATABASE_URL", "sqlite:///ai_service.db")
# SQLAlchemy 1.4+ requires postgresql:// but Railway/Render emit postgres://
if _db_url.startswith("postgres://"):
    _db_url = _db_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = _db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

db.init_app(app)


@app.route("/")
def hello():
    return "My First API !!"


@app.route("/health")
def health():
    return jsonify({"status": "ok"})
