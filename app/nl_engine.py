import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


DANGEROUS_PATTERNS = [
    r"\bDROP\b",
    r"\bTRUNCATE\b",
    r"\bALTER\b",
    r"\bCREATE\b",
    r"\bGRANT\b",
    r"\bREVOKE\b",
    r"\bATTACH\b",
    r"\bEXEC\b",
    r";\s*\w+",
    r"--",
    r"/\*",
]


@dataclass
class NLTranslation:
    sql: str
    params: Dict[str, Any] = field(default_factory=dict)
    operation: str = "SELECT"  # SELECT, INSERT, UPDATE, DELETE
    explanation: str = ""
    requires_confirmation: bool = False
    engine_mode: str = "deterministic"


def validate_sql_safety(sql: str) -> None:
    cleaned = sql.strip().rstrip(";")
    for pat in DANGEROUS_PATTERNS:
        if re.search(pat, cleaned, flags=re.IGNORECASE):
            raise ValueError(
                f"Blocked unsafe SQL construct matching security rule ({pat}). "
                "DDL, stacked statements, and SQL comments are prohibited."
            )
    upper = cleaned.upper()
    if not (
        upper.startswith("SELECT")
        or upper.startswith("WITH")
        or upper.startswith("INSERT")
        or upper.startswith("UPDATE")
        or upper.startswith("DELETE")
    ):
        raise ValueError("Only SELECT, INSERT, UPDATE, and DELETE operations are permitted.")

    if (upper.startswith("UPDATE") or upper.startswith("DELETE")) and "WHERE" not in upper:
        raise ValueError("Bulk UPDATE or DELETE without a WHERE clause is blocked for data safety.")


def _extract_quoted_strings(text: str) -> List[str]:
    return re.findall(r"['\"]([^'\"]+)['\"]", text)


def _try_llm_translation(prompt: str, schema_info: List[Dict[str, Any]]) -> Optional[NLTranslation]:
    api_key = os.getenv("OPENAI_API_KEY") or os.getenv("LLM_API_KEY")
    if not api_key:
        return None

    api_base = os.getenv("LLM_API_BASE", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")

    schema_text = "\n".join(
        f"- {t['table']} ({', '.join(c['name'] + ' ' + c['type'] for c in t['columns'])})"
        for t in schema_info
    )
    system_prompt = (
        "You are a database SQL translator. Convert the user's natural language request into a single "
        "safe parameterized SQL statement (SELECT, INSERT, UPDATE, or DELETE) using named parameters (:param). "
        "Never output DDL (DROP, ALTER, CREATE, TRUNCATE). Never use UPDATE/DELETE without WHERE.\n"
        f"Database Schema:\n{schema_text}\n"
        "Respond strictly in JSON: "
        '{"sql": "...", "params": {}, "operation": "SELECT|INSERT|UPDATE|DELETE", "explanation": "..."}'
    )

    payload = json.dumps({
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{api_base}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            sql = parsed["sql"].strip().rstrip(";")
            op = parsed.get("operation", sql.split()[0].upper()).upper()
            validate_sql_safety(sql)
            return NLTranslation(
                sql=sql,
                params=parsed.get("params", {}),
                operation=op,
                explanation=parsed.get("explanation", "Translated via configured LLM."),
                requires_confirmation=(op in {"DELETE", "UPDATE"}),
                engine_mode=f"llm:{model}",
            )
    except Exception:
        return None


def translate_natural_language(prompt: str, schema_info: List[Dict[str, Any]]) -> NLTranslation:
    raw = prompt.strip()
    if not raw:
        raise ValueError("Prompt cannot be empty.")

    # Reject explicit malicious SQL injection attempts immediately
    for pat in [r"\bDROP\s+TABLE\b", r"\bTRUNCATE\s+TABLE\b", r";\s*DROP\b", r"\bDELETE\s+FROM\s+\w+\s*$"]:
        if re.search(pat, raw, flags=re.IGNORECASE):
            raise ValueError("Security Guard: Destructive DDL or unfiltered mass-delete request was blocked.")

    # 1. Try optional LLM translation if API key is configured
    llm_result = _try_llm_translation(raw, schema_info)
    if llm_result:
        return llm_result

    low = raw.lower()
    quoted = _extract_quoted_strings(raw)

    # 2. Schema / Help queries
    if any(k in low for k in ["show tables", "mostrar tablas", "schema", "esquema", "tablas"]):
        sql = (
            "SELECT c.id AS category_id, c.name AS category_name, COUNT(p.id) AS total_products "
            "FROM categories c LEFT JOIN products p ON c.id = p.category_id "
            "GROUP BY c.id, c.name ORDER BY c.id"
        )
        return NLTranslation(
            sql=sql,
            operation="SELECT",
            explanation="Summarizing database categories and product counts.",
        )

    # 3. INSERT product
    if any(k in low for k in ["add product", "insert product", "new product", "crear producto", "agregar producto", "nuevo producto"]):
        name = quoted[0] if quoted else None
        if not name:
            m_name = re.search(r"(?:product|producto)\s+([a-zA-Z0-9\s\-]+?)(?:\s+(?:price|precio|stock|in|en|category|categoria)|$)", raw, re.I)
            name = m_name.group(1).strip() if m_name else "Smart SSD 1TB"

        m_price = re.search(r"(?:price|precio)\s*(?:of|de|=|:)?\s*\$?\s*(\d+(?:\.\d+)?)", low)
        price = float(m_price.group(1)) if m_price else 59.99

        m_stock = re.search(r"(?:stock|cantidad|qty)\s*(?:of|de|=|:)?\s*(\d+)", low)
        stock = int(m_stock.group(1)) if m_stock else 20

        cat_id = 1
        if "furniture" in low or "mueble" in low:
            cat_id = 2
        elif "book" in low or "libro" in low:
            cat_id = 3
        elif "cloud" in low or "nube" in low:
            cat_id = 4

        return NLTranslation(
            sql="INSERT INTO products (name, category_id, price, stock) VALUES (:name, :category_id, :price, :stock)",
            params={"name": name, "category_id": cat_id, "price": price, "stock": stock},
            operation="INSERT",
            explanation=f"Inserting new product '{name}' (price={price}, stock={stock}, category_id={cat_id}).",
            requires_confirmation=False,
        )

    # 4. INSERT customer
    if any(k in low for k in ["add customer", "insert customer", "new customer", "agregar cliente", "nuevo cliente", "crear cliente"]):
        name = quoted[0] if len(quoted) >= 1 else "Valeria Gomez"
        m_email = re.search(r"[\w\.\-]+@[\w\.\-]+\.\w+", raw)
        email = m_email.group(0) if m_email else f"{name.lower().replace(' ', '.')}@example.com"
        m_country = re.search(r"(?:country|pais|país|from|de)\s+['\"]?([A-Za-z]+)['\"]?", raw, re.I)
        country = m_country.group(1) if m_country else "Peru"
        return NLTranslation(
            sql="INSERT INTO customers (full_name, email, country) VALUES (:full_name, :email, :country)",
            params={"full_name": name, "email": email, "country": country},
            operation="INSERT",
            explanation=f"Registering new customer '{name}' ({email}, {country}).",
            requires_confirmation=False,
        )

    # 5. UPDATE product price or stock
    if any(k in low for k in ["update ", "change ", "set ", "actualizar ", "cambiar ", "modificar "]):
        m_id = re.search(r"\bid\s*(?:=|:)?\s*(\d+)", low)
        m_price = re.search(r"(?:price|precio).*?(?:to|a|=)\s*\$?\s*(\d+(?:\.\d+)?)", low)
        m_stock = re.search(r"(?:stock|cantidad).*?(?:to|a|=)\s*(\d+)", low)

        if m_price:
            new_price = float(m_price.group(1))
            if m_id:
                pid = int(m_id.group(1))
                return NLTranslation(
                    sql="UPDATE products SET price = :price WHERE id = :id",
                    params={"price": new_price, "id": pid},
                    operation="UPDATE",
                    explanation=f"Updating product id={pid} price to ${new_price:.2f}.",
                    requires_confirmation=True,
                )
            elif quoted:
                pname = quoted[0]
                return NLTranslation(
                    sql="UPDATE products SET price = :price WHERE LOWER(name) LIKE LOWER(:name)",
                    params={"price": new_price, "name": f"%{pname}%"},
                    operation="UPDATE",
                    explanation=f"Updating price of product matching '{pname}' to ${new_price:.2f}.",
                    requires_confirmation=True,
                )

        if m_stock:
            new_stock = int(m_stock.group(1))
            if m_id:
                pid = int(m_id.group(1))
                return NLTranslation(
                    sql="UPDATE products SET stock = :stock WHERE id = :id",
                    params={"stock": new_stock, "id": pid},
                    operation="UPDATE",
                    explanation=f"Updating stock of product id={pid} to {new_stock}.",
                    requires_confirmation=True,
                )
            elif quoted:
                pname = quoted[0]
                return NLTranslation(
                    sql="UPDATE products SET stock = :stock WHERE LOWER(name) LIKE LOWER(:name)",
                    params={"stock": new_stock, "name": f"%{pname}%"},
                    operation="UPDATE",
                    explanation=f"Updating stock of product matching '{pname}' to {new_stock}.",
                    requires_confirmation=True,
                )

        raise ValueError("Please specify what to update (e.g., \"Update stock of 'Mechanical Keyboard' to 40\" or \"Update price of product id 1 to 99.50\").")

    # 6. DELETE product or customer (always requires explicit confirmation)
    if any(k in low for k in ["delete ", "remove ", "eliminar ", "borrar "]):
        m_id = re.search(r"\bid\s*(?:=|:)?\s*(\d+)", low)
        if "customer" in low or "cliente" in low:
            if m_id:
                cid = int(m_id.group(1))
                return NLTranslation(
                    sql="DELETE FROM customers WHERE id = :id",
                    params={"id": cid},
                    operation="DELETE",
                    explanation=f"Deleting customer with id={cid}.",
                    requires_confirmation=True,
                )
            elif quoted:
                cname = quoted[0]
                return NLTranslation(
                    sql="DELETE FROM customers WHERE LOWER(full_name) LIKE LOWER(:name)",
                    params={"name": f"%{cname}%"},
                    operation="DELETE",
                    explanation=f"Deleting customer matching '{cname}'.",
                    requires_confirmation=True,
                )
        else:
            if m_id:
                pid = int(m_id.group(1))
                return NLTranslation(
                    sql="DELETE FROM products WHERE id = :id",
                    params={"id": pid},
                    operation="DELETE",
                    explanation=f"Deleting product with id={pid}.",
                    requires_confirmation=True,
                )
            elif quoted:
                pname = quoted[0]
                return NLTranslation(
                    sql="DELETE FROM products WHERE LOWER(name) LIKE LOWER(:name)",
                    params={"name": f"%{pname}%"},
                    operation="DELETE",
                    explanation=f"Deleting product matching '{pname}'.",
                    requires_confirmation=True,
                )
        raise ValueError("Safety Guard: Please specify a target id or quoted name to delete (e.g., \"Delete product 'Mechanical Keyboard'\").")

    # 7. Aggregations & Analytics
    if any(k in low for k in ["sales by category", "ventas por categoria", "ventas por categoría", "total sales", "ventas totales"]):
        return NLTranslation(
            sql=(
                "SELECT c.name AS category, COUNT(o.id) AS total_orders, "
                "COALESCE(SUM(o.quantity), 0) AS units_sold, "
                "ROUND(COALESCE(SUM(o.total_amount), 0), 2) AS revenue "
                "FROM categories c "
                "LEFT JOIN products p ON c.id = p.category_id "
                "LEFT JOIN orders o ON p.id = o.product_id "
                "GROUP BY c.id, c.name ORDER BY revenue DESC"
            ),
            operation="SELECT",
            explanation="Aggregating total orders, units sold, and revenue grouped by product category.",
        )

    if any(k in low for k in ["orders by status", "pedidos por estado", "count orders", "contar pedidos"]):
        return NLTranslation(
            sql=(
                "SELECT status, COUNT(*) AS order_count, ROUND(SUM(total_amount), 2) AS total_revenue "
                "FROM orders GROUP BY status ORDER BY order_count DESC"
            ),
            operation="SELECT",
            explanation="Counting orders and total revenue grouped by order status.",
        )

    # 8. Orders listing
    if any(k in low for k in ["order", "orders", "pedido", "pedidos", "venta", "ventas"]):
        return NLTranslation(
            sql=(
                "SELECT o.id, c.full_name AS customer, p.name AS product, "
                "o.quantity, o.total_amount, o.status, o.created_at "
                "FROM orders o "
                "JOIN customers c ON o.customer_id = c.id "
                "JOIN products p ON o.product_id = p.id "
                "ORDER BY o.id DESC"
            ),
            operation="SELECT",
            explanation="Retrieving orders joined with customer and product details.",
        )

    # 9. Customers queries
    if any(k in low for k in ["customer", "customers", "cliente", "clientes"]):
        m_country = re.search(r"(?:from|in|de|en)\s+([A-Za-z]+)", raw, re.I)
        if m_country and m_country.group(1).lower() not in {"the", "all", "los", "las"}:
            country = m_country.group(1)
            return NLTranslation(
                sql="SELECT id, full_name, email, country FROM customers WHERE LOWER(country) = LOWER(:country) ORDER BY id",
                params={"country": country},
                operation="SELECT",
                explanation=f"Filtering customers located in '{country}'.",
            )
        return NLTranslation(
            sql="SELECT id, full_name, email, country FROM customers ORDER BY id",
            operation="SELECT",
            explanation="Listing all registered customers.",
        )

    # 10. Top-N / Filtered Product queries
    m_top = re.search(r"\btop\s+(\d+)\b", low)
    if m_top or any(k in low for k in ["expensive", "cheapest", "caro", "caros", "barato", "baratos"]):
        limit = int(m_top.group(1)) if m_top else 5
        direction = "ASC" if any(k in low for k in ["cheapest", "barato", "baratos", "lowest"]) else "DESC"
        return NLTranslation(
            sql=(
                f"SELECT p.id, p.name, c.name AS category, p.price, p.stock "
                f"FROM products p JOIN categories c ON p.category_id = c.id "
                f"ORDER BY p.price {direction} LIMIT :limit"
            ),
            params={"limit": limit},
            operation="SELECT",
            explanation=f"Returning top {limit} products ordered by price ({direction}).",
        )

    m_lt = re.search(r"(?:cheaper than|less than|under|below|menor a|menos de|<)\s*\$?\s*(\d+(?:\.\d+)?)", low)
    if m_lt:
        max_p = float(m_lt.group(1))
        return NLTranslation(
            sql=(
                "SELECT p.id, p.name, c.name AS category, p.price, p.stock "
                "FROM products p JOIN categories c ON p.category_id = c.id "
                "WHERE p.price < :max_price ORDER BY p.price ASC"
            ),
            params={"max_price": max_p},
            operation="SELECT",
            explanation=f"Listing products priced below ${max_p:.2f}.",
        )

    m_gt = re.search(r"(?:greater than|more than|over|above|mayor a|mas de|más de|>)\s*\$?\s*(\d+(?:\.\d+)?)", low)
    if m_gt:
        min_p = float(m_gt.group(1))
        return NLTranslation(
            sql=(
                "SELECT p.id, p.name, c.name AS category, p.price, p.stock "
                "FROM products p JOIN categories c ON p.category_id = c.id "
                "WHERE p.price > :min_price ORDER BY p.price DESC"
            ),
            params={"min_price": min_p},
            operation="SELECT",
            explanation=f"Listing products priced above ${min_p:.2f}.",
        )

    if any(k in low for k in ["product", "products", "producto", "productos", "inventory", "inventario", "catalog"]):
        return NLTranslation(
            sql=(
                "SELECT p.id, p.name, c.name AS category, p.price, p.stock "
                "FROM products p JOIN categories c ON p.category_id = c.id ORDER BY p.id"
            ),
            operation="SELECT",
            explanation="Listing all products with their category, price, and current stock.",
        )

    if any(k in low for k in ["categor", "categories", "categorías", "categorias"]):
        return NLTranslation(
            sql="SELECT id, name, description FROM categories ORDER BY id",
            operation="SELECT",
            explanation="Listing all product categories.",
        )

    if any(k in low for k in ["audit", "history", "historial", "logs"]):
        return NLTranslation(
            sql="SELECT id, user_prompt, operation, rows_affected, status, created_at FROM chat_audit_logs ORDER BY id DESC LIMIT 20",
            operation="SELECT",
            explanation="Showing the latest 20 chatbot database audit log entries.",
        )

    raise ValueError(
        "Could not map that request automatically. Try examples like: "
        "'Show all products', 'Total sales by category', "
        "\"Add product 'USB Hub' price 29.90 stock 15\", "
        "\"Update stock of 'USB Hub' to 40\", or \"Delete product 'USB Hub'\"."
    )
