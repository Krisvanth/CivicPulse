from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from civicpulse.db.models import Base, DepartmentRegistry
from civicpulse.logging_config import get_logger
from civicpulse.skills.loader import SkillLoader

logger = get_logger("civicpulse.db.database")


class Database:
    """Manages SQLAlchemy engine, sessions, schema init, and department seeding."""

    def __init__(self, database_url: str) -> None:
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine: Engine = create_engine(
            database_url,
            connect_args=connect_args,
            future=True,
        )
        if database_url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )

    def init_schema(self) -> None:
        Base.metadata.create_all(bind=self.engine)

    def seed_departments(self, skill_loader: SkillLoader) -> int:
        inserted = 0
        with self.session_scope() as session:
            for record in skill_loader.get_department_routing_records():
                existing = session.execute(
                    select(DepartmentRegistry).where(
                        DepartmentRegistry.department_name == record["department_name"]
                    )
                ).scalar_one_or_none()
                if existing is None:
                    session.add(
                        DepartmentRegistry(
                            department_name=str(record["department_name"]),
                            department_email=str(record["department_email"]),
                            jurisdiction=str(record["jurisdiction"]),
                            active=bool(record["active"]),
                        )
                    )
                    inserted += 1
        logger.info("Synchronized department registry", extra={"structured": {"inserted": inserted}})
        return inserted

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


def init_database(database_url: str, skill_loader: SkillLoader | None = None) -> Database:
    db = Database(database_url)
    db.init_schema()
    if skill_loader is not None:
        db.seed_departments(skill_loader)
    return db
