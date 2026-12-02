# NL2DB Chatbot — Query & Manipulate Databases via Natural Language

[![NL2DB Chatbot CI/CD Pipeline](https://github.com/LunaEdin22/nl-sql-chatbot/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/LunaEdin22/nl-sql-chatbot/actions)

A full-stack conversational chatbot application built with **FastAPI**, **SQLAlchemy**, **PostgreSQL / SQLite**, **Docker**, and **GitHub Actions** that translates English and Spanish natural language requests into safe, parameterized SQL queries and mutations (`SELECT`, `INSERT`, `UPDATE`, `DELETE`).

## Key Capabilities
- **Query & Manipulate in Natural Language:** Ask questions (*"Total sales by category"*, *"Top 3 most expensive products"*) or modify records (*"Add product 'NVMe SSD 2TB' price 149.90 stock 18"*, *"Update stock of 'NVMe SSD 2TB' to 45"*, *"Delete product 'NVMe SSD 2TB'"*).
- **Dual-Mode Translation Engine:** Supports OpenAI-compatible LLMs (`OPENAI_API_KEY`) and ships with a zero-dependency deterministic NL-to-SQL engine so the app runs reliably in any cloud environment.
- **SQL Security Firewall:** Parameterized SQLAlchemy bindings, DDL/comment/stacked-statement rejection (`DROP TABLE` blocked with HTTP 400), and mandatory confirmation flow for `UPDATE` and `DELETE`.
- **Automated CI/CD & Cloud Blueprint:** GitHub Actions tests against both SQLite and live PostgreSQL 16 containers, validates the Docker image, and deploys automatically to **Render** via [`render.yaml`](render.yaml).

## Live Cloud Deployment (Render + Managed PostgreSQL)
- **Live Chatbot UI:** [https://nl2db-chatbot.onrender.com](https://nl2db-chatbot.onrender.com)
- **Interactive Swagger API:** [https://nl2db-chatbot.onrender.com/docs](https://nl2db-chatbot.onrender.com/docs)
- **Health Check:** [https://nl2db-chatbot.onrender.com/health](https://nl2db-chatbot.onrender.com/health)

## Quick Start (Local)
```bash
pip install -r app/requirements.txt
uvicorn app.main:app --reload --port 8000
```
Open `http://localhost:8000` for the interactive Chatbot UI or `http://localhost:8000/docs` for Swagger API docs.

## Run Automated Tests
```bash
pytest tests/test_chatbot.py -v
```

## Run with Docker Compose (App + PostgreSQL 16)
```bash
docker compose up --build
```
