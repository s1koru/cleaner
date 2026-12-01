import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / '.env'
load_dotenv(ENV_FILE)

DATA_DIR = (ROOT / os.getenv('DATA_DIR', '.cleaner-data')).resolve()
DATABASE_URL = os.getenv('DATABASE_URL', f'sqlite:///{DATA_DIR.as_posix()}/cleaner.sqlite3')
PUBLIC_ORIGIN = os.getenv('PUBLIC_ORIGIN', 'http://127.0.0.1:8765').rstrip('/')
origin = urlsplit(PUBLIC_ORIGIN)
if not origin.hostname or origin.username or origin.path or origin.query or origin.fragment:
    raise RuntimeError('PUBLIC_ORIGIN должен содержать только схему, адрес и порт.')
if origin.scheme != 'https' and not (
    origin.scheme == 'http' and origin.hostname in {'localhost', '127.0.0.1', '::1'}
):
    raise RuntimeError('Для публичного адреса нужен HTTPS.')

SECURE_COOKIE = origin.scheme == 'https'
SESSION_COOKIE = '__Host-cleaner' if SECURE_COOKIE else 'cleaner_local'
FRONTEND = ROOT / 'frontend' / 'dist'
IOS_ORIGIN = 'capacitor://localhost' if os.getenv('CLEANER_IOS_ENABLED') == '1' else None

