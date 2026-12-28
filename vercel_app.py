"""The API as Vercel runs it, for the public demo. `python vercel_app.py` prepares the database during the build. See docs/vercel.md."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]
# The database's direct address. Live updates and time zones do not work through its shared one.
if direct := os.environ.get("DATABASE_URL_UNPOOLED"):
    os.environ["DATABASE_URL"] = direct
for name, value in {"ENVIRONMENT": "public-demo", "DEMO_LIVE": "true", "STREAM_SECONDS": "120", "PROXIES": "1", "RAW_MESSAGE_DAYS": "1",
                    "PUBLIC_URL": f"https://{os.environ.get('VERCEL_PROJECT_PRODUCTION_URL', 'localhost')}"}.items():
    os.environ.setdefault(name, value)

from app.main import app  # noqa: E402, F401  Vercel looks for this name at the top level


def prepare() -> None:
    from alembic import command
    from alembic.config import Config
    from app.config import settings
    from app.seed import seed
    config = Config(str(ROOT / "backend" / "alembic.ini"))
    command.upgrade(config, "head")
    seed(settings().database_url)
    print("The demo database is ready")


if __name__ == "__main__":
    if os.environ.get("DATABASE_URL"):
        prepare()
    else:
        print("No database is connected yet, so nothing was prepared")
