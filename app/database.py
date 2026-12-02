import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_SQLITE_URL = f"sqlite:///{(DATA_DIR / 'chatbot.db').as_posix()}"


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", DEFAULT_SQLITE_URL).strip()
    # Render / Heroku sometimes supply postgres:// instead of postgresql://
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    return url


def create_db_engine(db_url: Optional[str] = None) -> Engine:
    url = db_url or get_database_url()
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = create_db_engine()


SCHEMA_SQL_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(80) NOT NULL UNIQUE,
        description VARCHAR(200)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name VARCHAR(120) NOT NULL,
        category_id INTEGER NOT NULL,
        price NUMERIC(10, 2) NOT NULL,
        stock INTEGER NOT NULL DEFAULT 0,
        FOREIGN KEY (category_id) REFERENCES categories(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name VARCHAR(120) NOT NULL,
        email VARCHAR(120) NOT NULL UNIQUE,
        country VARCHAR(60) NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER NOT NULL,
        product_id INTEGER NOT NULL,
        quantity INTEGER NOT NULL,
        total_amount NUMERIC(10, 2) NOT NULL,
        status VARCHAR(30) NOT NULL DEFAULT 'completed',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (customer_id) REFERENCES customers(id),
        FOREIGN KEY (product_id) REFERENCES products(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chat_audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_prompt TEXT NOT NULL,
        generated_sql TEXT NOT NULL,
        operation VARCHAR(20) NOT NULL,
        rows_affected INTEGER NOT NULL DEFAULT 0,
        status VARCHAR(20) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """
]

POSTGRES_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS categories (
        id SERIAL PRIMARY KEY,
        name VARCHAR(80) NOT NULL UNIQUE,
        description VARCHAR(200)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS products (
        id SERIAL PRIMARY KEY,
        name VARCHAR(120) NOT NULL,
        category_id INTEGER NOT NULL REFERENCES categories(id),
        price NUMERIC(10, 2) NOT NULL,
        stock INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS customers (
        id SERIAL PRIMARY KEY,
        full_name VARCHAR(120) NOT NULL,
        email VARCHAR(120) NOT NULL UNIQUE,
        country VARCHAR(60) NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS orders (
        id SERIAL PRIMARY KEY,
        customer_id INTEGER NOT NULL REFERENCES customers(id),
        product_id INTEGER NOT NULL REFERENCES products(id),
        quantity INTEGER NOT NULL,
        total_amount NUMERIC(10, 2) NOT NULL,
        status VARCHAR(30) NOT NULL DEFAULT 'completed',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chat_audit_logs (
        id SERIAL PRIMARY KEY,
        user_prompt TEXT NOT NULL,
        generated_sql TEXT NOT NULL,
        operation VARCHAR(20) NOT NULL,
        rows_affected INTEGER NOT NULL DEFAULT 0,
        status VARCHAR(20) NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """
]


def init_db(target_engine: Engine = engine, force_reset: bool = False) -> None:
    is_sqlite = str(target_engine.url).startswith("sqlite")
    stmts = SCHEMA_SQL_STATEMENTS if is_sqlite else POSTGRES_SCHEMA_STATEMENTS

    with target_engine.begin() as conn:
        if force_reset:
            for tbl in ["chat_audit_logs", "orders", "products", "customers", "categories"]:
                conn.execute(text(f"DROP TABLE IF EXISTS {tbl}"))
        for stmt in stmts:
            conn.execute(text(stmt))

        count = conn.execute(text("SELECT COUNT(*) FROM categories")).scalar()
        if count == 0:
            seed_data(conn)


def seed_data(conn) -> None:
    categories = [
        {"name": "Electronics", "description": "Computers, accessories and peripherals"},
        {"name": "Furniture", "description": "Ergonomic desks and office chairs"},
        {"name": "Books", "description": "Database engineering and software books"},
        {"name": "Cloud", "description": "Cloud credits and DevOps tooling licenses"},
    ]
    for c in categories:
        conn.execute(
            text("INSERT INTO categories (name, description) VALUES (:name, :description)"),
            c,
        )

    cat_rows = conn.execute(text("SELECT id, name FROM categories")).fetchall()
    cat_map = {row[1]: row[0] for row in cat_rows}

    products = [
        {"name": "Mechanical Keyboard RGB", "category_id": cat_map["Electronics"], "price": 89.90, "stock": 35},
        {"name": "4K USB-C Monitor 27", "category_id": cat_map["Electronics"], "price": 349.00, "stock": 14},
        {"name": "Wireless Ergonomic Mouse", "category_id": cat_map["Electronics"], "price": 45.50, "stock": 50},
        {"name": "Standing Desk Pro", "category_id": cat_map["Furniture"], "price": 420.00, "stock": 8},
        {"name": "Mesh Office Chair", "category_id": cat_map["Furniture"], "price": 230.00, "stock": 12},
        {"name": "Designing Data-Intensive Apps", "category_id": cat_map["Books"], "price": 42.00, "stock": 40},
        {"name": "T-SQL Querying Guide", "category_id": cat_map["Books"], "price": 38.50, "stock": 28},
        {"name": "DevOps CI/CD Starter Pack", "category_id": cat_map["Cloud"], "price": 120.00, "stock": 100},
    ]
    for p in products:
        conn.execute(
            text("INSERT INTO products (name, category_id, price, stock) VALUES (:name, :category_id, :price, :stock)"),
            p,
        )

    customers = [
        {"full_name": "Edinson Luna", "email": "edinson@upt.edu.pe", "country": "Peru"},
        {"full_name": "Carlos Palacios", "email": "carlos@upt.edu.pe", "country": "Peru"},
        {"full_name": "Sofia Martinez", "email": "sofia@cloudlabs.io", "country": "Chile"},
        {"full_name": "Liam Carter", "email": "liam@acme.com", "country": "USA"},
        {"full_name": "Emma Lindqvist", "email": "emma@nordic.se", "country": "Sweden"},
    ]
    for cust in customers:
        conn.execute(
            text("INSERT INTO customers (full_name, email, country) VALUES (:full_name, :email, :country)"),
            cust,
        )

    cust_rows = conn.execute(text("SELECT id, full_name FROM customers")).fetchall()
    cust_map = {row[1]: row[0] for row in cust_rows}
    prod_rows = conn.execute(text("SELECT id, name, price FROM products")).fetchall()
    prod_map = {row[1]: (row[0], float(row[2])) for row in prod_rows}

    orders = [
        ("Edinson Luna", "Mechanical Keyboard RGB", 2, "completed"),
        ("Edinson Luna", "Designing Data-Intensive Apps", 1, "completed"),
        ("Carlos Palacios", "4K USB-C Monitor 27", 1, "completed"),
        ("Sofia Martinez", "Standing Desk Pro", 1, "pending"),
        ("Liam Carter", "DevOps CI/CD Starter Pack", 3, "completed"),
        ("Emma Lindqvist", "Mesh Office Chair", 2, "shipped"),
        ("Carlos Palacios", "T-SQL Querying Guide", 2, "completed"),
    ]
    for cname, pname, qty, status in orders:
        pid, price = prod_map[pname]
        conn.execute(
            text(
                "INSERT INTO orders (customer_id, product_id, quantity, total_amount, status) "
                "VALUES (:customer_id, :product_id, :quantity, :total_amount, :status)"
            ),
            {
                "customer_id": cust_map[cname],
                "product_id": pid,
                "quantity": qty,
                "total_amount": round(price * qty, 2),
                "status": status,
            },
        )


def get_schema_summary(target_engine: Engine = engine) -> List[Dict[str, Any]]:
    insp = inspect(target_engine)
    tables_info = []
    with target_engine.connect() as conn:
        for table_name in insp.get_table_names():
            cols = [
                {"name": col["name"], "type": str(col["type"])}
                for col in insp.get_columns(table_name)
            ]
            row_count = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar()
            tables_info.append({
                "table": table_name,
                "row_count": int(row_count or 0),
                "columns": cols,
            })
    return tables_info


def execute_sql_query(
    sql: str,
    params: Optional[Dict[str, Any]] = None,
    target_engine: Engine = engine,
) -> Tuple[List[str], List[Dict[str, Any]], int, float]:
    start = time.perf_counter()
    params = params or {}
    normalized = sql.strip().upper()

    if normalized.startswith("SELECT") or normalized.startswith("WITH"):
        with target_engine.connect() as conn:
            result = conn.execute(text(sql), params)
            columns = list(result.keys())
            rows = []
            for r in result.fetchall():
                row_dict = {}
                for idx, col in enumerate(columns):
                    val = r[idx]
                    row_dict[col] = float(val) if hasattr(val, "as_tuple") else val
                rows.append(row_dict)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return columns, rows, len(rows), elapsed_ms
    else:
        with target_engine.begin() as conn:
            result = conn.execute(text(sql), params)
            affected = int(result.rowcount if result.rowcount is not None else 0)
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return [], [], affected, elapsed_ms


def log_audit(
    prompt: str,
    sql: str,
    operation: str,
    rows_affected: int,
    status: str,
    target_engine: Engine = engine,
) -> None:
    try:
        with target_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO chat_audit_logs (user_prompt, generated_sql, operation, rows_affected, status) "
                    "VALUES (:prompt, :sql, :op, :rows, :status)"
                ),
                {"prompt": prompt, "sql": sql, "op": operation, "rows": rows_affected, "status": status},
            )
    except Exception:
        pass
