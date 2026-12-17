from alembic import context

from app.db.models import Base
from app.db.session import get_engine


def include(obj, name, type_, reflected, compare_to):  # type: ignore[no-untyped-def]
    return not (type_ == "table" and name.startswith("memories_fts"))


with get_engine().connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, include_object=include)
    with context.begin_transaction():
        context.run_migrations()
    connection.commit()
