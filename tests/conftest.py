import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def data_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("appdata")
    os.environ["DATA_ROOT"] = str(root)
    os.environ["ADMIN_EMAIL"] = "admin@test.local"
    os.environ["ADMIN_PASSWORD"] = "admin-pass-123"
    os.environ["AI_PROVIDER"] = "demo"
    return root


@pytest.fixture(scope="session")
def client(data_root):
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)
