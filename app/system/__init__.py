"""Flask-free System (domain + raw SQL) core package for BeeStrike.

Modules in this package encapsulate business rules, domain invariants, and
parameterized raw SQL queries through psycopg 3. They never import Flask or
depend on HTTP/request context; callers pass an explicit ``psycopg.Connection``.
"""
