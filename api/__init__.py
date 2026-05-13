import os

from dotenv import load_dotenv
from flask import Flask
from flask_cors import CORS

from database import db

load_dotenv()

app = Flask(__name__)
CORS(app)

app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", "sqlite:///ai_service.db"
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
# Set SECRET_KEY via env var in production
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

db.init_app(app)


@app.route("/")
def hello():
    return "My First API !!"
