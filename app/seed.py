"""载入业务数据（商品、顾客、订单）。可重复执行：已有记录按 JSON 更新，不删除，也不碰会话等运行时数据。"""
import json
from datetime import datetime, timezone
from .config import DATA_DIR, load_settings
from .db import CustomerRow, ProductRow, OrderRow
from .models import Customer, Product, Order
from .store import Store


def _same(a, b):
    # SQLite 读回的时间没有时区（按 UTC 存），比较前统一补上
    if isinstance(a, datetime) and isinstance(b, datetime):
        a, b = (x.replace(tzinfo=timezone.utc) if x.tzinfo is None else x for x in (a, b))
    return a == b


def seed(store):
    changed = 0
    with store.session() as db, db.begin():
        for model, name, table in [(Customer,'customers.json',CustomerRow),
                                   (Product,'products.json',ProductRow),(Order,'orders.json',OrderRow)]:
            for raw in json.loads((DATA_DIR/name).read_text()):
                item = model.model_validate(raw)
                values = item.model_dump()
                key = item.sku if isinstance(item,Product) else item.id
                row = db.get(table,key)
                if row is None:
                    db.add(table(**values))
                    changed += 1
                    continue
                # JSON 是业务数据的唯一来源：字段不一致时以 JSON 为准
                current = model.model_validate(row).model_dump()
                for field, value in values.items():
                    if not _same(current[field], value):
                        setattr(row, field, value)
                        changed += 1
            db.flush()
    return changed


if __name__ == '__main__':
    n = seed(Store(load_settings().database_url))
    print(f'Seed data in sync ({n} records/fields written).')
