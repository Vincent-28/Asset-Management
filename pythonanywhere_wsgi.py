"""PythonAnywhere WSGI entry point. Keep the key outside the project."""
import os
from pathlib import Path
import sys

home = Path.home()
sys.path.insert(0, str(home / "it_asset_management"))
os.environ["APP_ENV"] = "production"
os.environ["SECRET_KEY"] = (home / ".it_asset_management_key").read_text(encoding="utf-8").strip()
if not os.environ["SECRET_KEY"]:
    raise RuntimeError("Missing application secret key")

from app import app as application
