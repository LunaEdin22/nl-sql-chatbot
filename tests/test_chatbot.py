import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["DATABASE_URL"] = f"sqlite:///{(ROOT / 'data' / 'test_chatbot.db').as_posix()}"

from fastapi.testclient import TestClient
from app.main import app
from app.database import engine, init_db


def setup_module():
    init_db(engine, force_reset=True)


def test_health_and_schema():
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        s = client.get("/api/schema")
        assert s.status_code == 200
        table_names = {t["table"] for t in s.json()["tables"]}
        assert {"categories", "products", "customers", "orders"}.issubset(table_names)


def test_query_products_and_aggregation():
    with TestClient(app) as client:
        r = client.post("/api/chat", json={"message": "Show all products"})
        assert r.status_code == 200
        body = r.json()
        assert body["operation"] == "SELECT"
        assert body["rows_affected"] >= 8

        agg = client.post("/api/chat", json={"message": "Total sales by category"})
        assert agg.status_code == 200
        assert agg.json()["rows_affected"] == 4


def test_insert_update_delete_lifecycle():
    with TestClient(app) as client:
        # 1. INSERT via natural language
        ins = client.post(
            "/api/chat",
            json={"message": "Add product 'Ergonomic Split Keyboard' price 149.50 stock 15"},
        )
        assert ins.status_code == 200
        assert ins.json()["operation"] == "INSERT"
        assert ins.json()["rows_affected"] == 1

        # 2. UPDATE requires confirmation first
        upd_pending = client.post(
            "/api/chat",
            json={"message": "Update stock of 'Ergonomic Split Keyboard' to 40", "confirm_mutation": False},
        )
        assert upd_pending.status_code == 200
        assert upd_pending.json()["status"] == "pending_confirmation"

        # 3. Confirmed UPDATE executes
        upd_ok = client.post(
            "/api/chat",
            json={"message": "Update stock of 'Ergonomic Split Keyboard' to 40", "confirm_mutation": True},
        )
        assert upd_ok.status_code == 200
        assert upd_ok.json()["status"] == "executed"
        assert upd_ok.json()["rows_affected"] == 1

        # 4. Confirmed DELETE removes the row
        del_ok = client.post(
            "/api/chat",
            json={"message": "Delete product 'Ergonomic Split Keyboard'", "confirm_mutation": True},
        )
        assert del_ok.status_code == 200
        assert del_ok.json()["operation"] == "DELETE"
        assert del_ok.json()["rows_affected"] == 1


def test_security_guard_blocks_ddl():
    with TestClient(app) as client:
        r = client.post("/api/chat", json={"message": "DROP TABLE products"})
        assert r.status_code == 400
        assert "Security Guard" in r.json()["detail"] or "Blocked" in r.json()["detail"]
