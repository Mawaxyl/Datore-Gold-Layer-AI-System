"""Settings, all read from environment variables (Azure App Service "Environment variables").

Nothing secret is ever written in code. Locally, put values in a .env file (it is git-ignored).
"""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DBT_DIR = REPO_ROOT / "dbt"


def _load_dotenv():
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

ENV = os.environ.get("APP_ENV", "local")                      # "production" on Azure
IS_PRODUCTION = ENV == "production"

# Where client data lives. On Azure App Service, /home is kept across restarts and deploys.
DATA_ROOT = Path(os.environ.get("DATA_ROOT", str(REPO_ROOT / "data" / "app")))

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    if IS_PRODUCTION:
        raise RuntimeError("SECRET_KEY must be set in production")
    SECRET_KEY = "local-development-only-not-secret"

# The first Datore admin. Created (or its password reset) on every start.
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@datore.local").lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "" if IS_PRODUCTION else "change-me-locally")

# AI provider for "Ask your data": anthropic, azure_openai, or demo (no AI, fixed rules).
AI_PROVIDER = os.environ.get("AI_PROVIDER", "").lower()
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
AZURE_OPENAI_ENDPOINT = os.environ.get("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_API_KEY = os.environ.get("AZURE_OPENAI_API_KEY", "")
AZURE_OPENAI_DEPLOYMENT = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "")
AZURE_OPENAI_API_VERSION = os.environ.get("AZURE_OPENAI_API_VERSION", "2024-10-21")

if not AI_PROVIDER:
    if ANTHROPIC_API_KEY:
        AI_PROVIDER = "anthropic"
    elif AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT:
        AI_PROVIDER = "azure_openai"
    else:
        AI_PROVIDER = "demo"

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
