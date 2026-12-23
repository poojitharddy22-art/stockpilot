"""
config.py - one place that loads all settings.

Every other file imports from here, so if a setting changes
we only edit .env, never the code.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = the folder that contains src/ (one level up from this file)
ROOT_DIR = Path(__file__).resolve().parent.parent

# Read the .env file and put its values into environment variables
load_dotenv(ROOT_DIR / ".env")

# os.getenv(name, default) -> use the default if the setting is missing
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
MAX_STEPS = int(os.getenv("MAX_STEPS", "15"))  # .env values are text, so convert
NUM_CTX = int(os.getenv("NUM_CTX", "8192"))  # how much text the model can hold in view at once
SHOP_NAME = os.getenv("SHOP_NAME", "Daisy & Co.")  # signs the supplier emails
# Orders above this value need an extra confirmation before approval
ORDER_APPROVAL_LIMIT = float(os.getenv("ORDER_APPROVAL_LIMIT", "3000"))

# Folder paths used across the project
DATA_DIR = ROOT_DIR / "data"
OUTBOX_DIR = ROOT_DIR / "outbox"
LOGS_DIR = ROOT_DIR / "logs"
DB_PATH = DATA_DIR / "stockpilot.db"  # the SQLite database file

# Create the folders if they don't exist yet
for folder in (DATA_DIR, OUTBOX_DIR, LOGS_DIR):
    folder.mkdir(exist_ok=True)