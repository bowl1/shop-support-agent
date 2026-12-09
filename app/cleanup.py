"""Delete expired sessions; runtime rows are removed by cascading foreign keys."""
from sqlalchemy import delete
from .db import SessionRow, utcnow
from .config import load_settings
from .store import Store


if __name__ == '__main__':
    with Store(load_settings().database_url).session() as db,db.begin():
        result=db.execute(delete(SessionRow).where(SessionRow.expires_at<=utcnow()))
        print(f'Deleted {result.rowcount} expired sessions.')
