import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def muat_env(path):
    """Baca file .env sederhana (KEY=VALUE) ke environment."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for baris in f:
            baris = baris.strip()
            if not baris or baris.startswith("#") or "=" not in baris:
                continue
            kunci, nilai = baris.split("=", 1)
            os.environ.setdefault(kunci.strip(), nilai.strip())


muat_env(os.path.join(BASE_DIR, ".env"))

SECRET_KEY = os.environ.get("SECRET_KEY", "")
DEBUG = os.environ.get("FLASK_DEBUG", "0") == "1"