"""Read-only business repository. Each tool call opens its own database session."""
from sqlalchemy import create_engine, select, event
from sqlalchemy.orm import sessionmaker
import os
import tempfile
from sqlalchemy.pool import NullPool
from .db import Base, CustomerRow, OrderRow, ProductRow
from .models import Customer, Order, Product

SQLITE_MEMORY = 'sqlite+pysqlite:///:memory:'


def make_engine(url):
    if url.startswith('sqlite') and ':memory:' in url:
        # 内存 SQLite 只有一个共享连接：内层 session 关闭时会回滚外层事务。
        # 改用临时文件，每个 session 有自己的连接，行为和 Postgres 一致。
        fd, path = tempfile.mkstemp(suffix='.db', prefix='hygge-test-')
        os.close(fd)
        engine = create_engine(f'sqlite+pysqlite:///{path}', connect_args={'check_same_thread': False, 'timeout': 30},
                               poolclass=NullPool)
        engine._temp_path = path
        return engine
    engine = create_engine(url, pool_pre_ping=True, pool_recycle=2700)
    if os.getenv('DATABASE_AUTHENTICATION', '').lower() == 'managedidentity':
        if engine.dialect.name != 'postgresql':
            raise ValueError('Managed identity requires PostgreSQL')
        from .database_auth import supply_database_token
        event.listen(engine, 'do_connect', supply_database_token)
    return engine


class Store:
    def __init__(self, url=SQLITE_MEMORY, *, create_schema=None):
        self.engine = make_engine(url)
        self._session = sessionmaker(self.engine, expire_on_commit=False)
        if create_schema if create_schema is not None else url.startswith('sqlite'):
            Base.metadata.create_all(self.engine)

    def dispose(self):
        self.engine.dispose()
        if path := getattr(self.engine, '_temp_path', None):
            os.unlink(path)

    def session(self):
        return self._session()

    def get_product(self, sku):
        with self.session() as db:
            row = db.get(ProductRow, sku)
            return Product.model_validate(row) if row else None

    def list_products(self):
        with self.session() as db:
            return [Product.model_validate(r) for r in db.scalars(select(ProductRow).order_by(ProductRow.sku))]

    def list_customers(self):
        with self.session() as db:
            return [Customer.model_validate(r) for r in db.scalars(select(CustomerRow).order_by(CustomerRow.demo_key))]

    def get_customer(self, key):
        with self.session() as db:
            row = db.scalar(select(CustomerRow).where(CustomerRow.demo_key == key))
            return Customer.model_validate(row) if row else None

    def get_order(self, order_id):
        with self.session() as db:
            row = db.get(OrderRow, order_id)
            return Order.model_validate(row) if row else None

    def orders_by_customer(self, customer_id):
        with self.session() as db:
            rows = db.scalars(select(OrderRow).where(OrderRow.customer_id == customer_id).order_by(OrderRow.ordered_at.desc()))
            return [Order.model_validate(r) for r in rows]
