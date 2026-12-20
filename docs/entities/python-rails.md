# Python Rails

Marks the application packages for deterministic computation, data access and tool execution.

## Source

- [`apps/python-models/app/__init__.py`](../../apps/python-models/app/__init__.py)

  This package marker keeps the application import boundary distinct from unrelated top-level app modules without runtime path rewriting.

- [`apps/python-models/app/python_models/__init__.py`](../../apps/python-models/app/python_models/__init__.py)

  This package marker owns the deterministic model, graph, Card, and domain modules imported by the Python application.
