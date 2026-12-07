"""Conexão com o PostgreSQL (configurável por variável de ambiente)."""
import os
import psycopg
from psycopg.rows import dict_row

DSN = os.environ.get("DATABASE_URL", "postgresql://app:app@localhost:5432/alerta_escolar")


def conectar(**kw):
    """Conexão em autocommit: cada função abre sua própria transação explícita
    (conn.transaction()) quando precisa de atomicidade."""
    return psycopg.connect(DSN, autocommit=True, row_factory=dict_row, **kw)
