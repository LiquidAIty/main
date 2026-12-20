# Application Database

Connects Python rails to PostgreSQL with application database credentials.

## Source

- [`apps/python-models/app/python_models/postgres.py`](../../apps/python-models/app/python_models/postgres.py)

  Opens Python-rails PostgreSQL connections from the one injected DATABASE_URL authority without a password fallback or secret-bearing error.

## Associated tests

- [`apps/python-models/app/python_models/test_postgres.py`](../../apps/python-models/app/python_models/test_postgres.py)
- [`apps/python-models/app/python_models/test_agentgraph_inspection.py`](../../apps/python-models/app/python_models/test_agentgraph_inspection.py)
- [`apps/python-models/app/python_models/test_project_isolation_postgres.py`](../../apps/python-models/app/python_models/test_project_isolation_postgres.py)
