from app.common.config import settings
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

database_url_corpus = settings.DATABASE_URL_CORPUS
database_url_users = settings.DATABASE_URL_USERS

# Retain fewer idle connections on small hosts. Keep SQLAlchemy's previous
# per-engine checkout ceiling (5 pooled + 10 overflow) during bursts.
pool_options = {
    "pool_size": settings.DB_POOL_SIZE,
    "max_overflow": 15 - settings.DB_POOL_SIZE,
}

engine_corpus = create_engine(
    url=database_url_corpus,
    echo=False,
    **pool_options,
)

engine_users = create_async_engine(
    url=database_url_users,
    echo=False,
    **pool_options,
)

SessionLocal_corpus = sessionmaker(
    bind=engine_corpus,
    autoflush=False,
    autocommit=False
)

SessionLocal_users = async_sessionmaker(
    bind=engine_users,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False
)



# fucntion to create one seesion
def get_db_corpus():
    db = SessionLocal_corpus()
    try:
        yield db
    finally:
        db.close()

async def get_db_users():
    db = SessionLocal_users()
    try:
        yield db
    finally:
        await db.close()
