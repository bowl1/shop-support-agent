"""测试数据库：设置了 TEST_DATABASE_URL 时用 Postgres（每个测试重建表），否则用临时 SQLite 文件。"""
import os
import pytest
from app.config import load_settings
from app.db import Base
from app.seed import seed
from app.store import Store


@pytest.fixture
def store():
    load_settings()
    url = os.getenv('TEST_DATABASE_URL')
    if url:
        store = Store(url, create_schema=False)
        Base.metadata.drop_all(store.engine)
        Base.metadata.create_all(store.engine)
    else:
        store = Store()
    seed(store)
    yield store
    store.dispose()
