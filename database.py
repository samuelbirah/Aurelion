from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
import os
from dotenv import load_dotenv
from pathlib import Path
import ssl

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# URL de base (peut contenir ?ssl-mode=REQUIRED)
DATABASE_URL = os.environ.get("DATABASE_URL", "mysql+aiomysql://root:@localhost:3306/aurelion")

# Nettoyage du paramètre ssl-mode (aiomysql ne le supporte pas)
if "?ssl-mode=REQUIRED" in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace("?ssl-mode=REQUIRED", "")

# Configuration SSL pour Aiven
connect_args = {}
if "aivencloud.com" in DATABASE_URL:
    # Contexte SSL minimal (sans vérification de certificat, acceptable pour le dev)
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE
    connect_args["ssl"] = ssl_ctx

engine = create_async_engine(
    DATABASE_URL,
    echo=True,
    pool_pre_ping=True,
    connect_args=connect_args
)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

Base = declarative_base()

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session