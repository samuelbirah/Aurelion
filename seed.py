import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from models import Product
from database import DATABASE_URL, Base
import uuid
from datetime import datetime, timezone

initial_products = [
    {
        'id': str(uuid.uuid4()),
        'name': "Essence d'Or",
        'price': 89.99,
        'image': 'https://images.pexels.com/photos/6945830/pexels-photo-6945830.jpeg',
        'stock': 25,
        'created_at': datetime.now(timezone.utc)
    },
    {
        'id': str(uuid.uuid4()),
        'name': 'Nuit Mystique',
        'price': 119.99,
        'image': 'https://images.pexels.com/photos/3997016/pexels-photo-3997016.jpeg',
        'stock': 15,
        'created_at': datetime.now(timezone.utc)
    },
    {
        'id': str(uuid.uuid4()),
        'name': 'Aurore Divine',
        'price': 95.00,
        'image': 'https://images.unsplash.com/photo-1737920459846-2d0318700658',
        'stock': 30,
        'created_at': datetime.now(timezone.utc)
    },
    {
        'id': str(uuid.uuid4()),
        'name': 'Éclat Éternel',
        'price': 149.99,
        'image': 'https://images.unsplash.com/photo-1774682060959-efe13b7a12b9',
        'stock': 10,
        'created_at': datetime.now(timezone.utc)
    },
]

async def seed_products():
    print("Seeding database...")
    engine = create_async_engine(DATABASE_URL, echo=True)
    async with engine.begin() as conn:
        # Créer les tables si elles n'existent pas
        await conn.run_sync(Base.metadata.create_all)
        
        # Vérifier si la table products contient déjà des données
        result = await conn.execute(text("SELECT COUNT(*) FROM products"))
        count = result.scalar()
        if count > 0:
            print(f"Database already contains {count} products. Skipping seed.")
            return
        
        # Insertion des produits
        for p in initial_products:
            await conn.execute(
                text("""
                    INSERT INTO products (id, name, price, image, stock, created_at)
                    VALUES (:id, :name, :price, :image, :stock, :created_at)
                """),
                p
            )
        print(f"Successfully seeded {len(initial_products)} products!")
    await engine.dispose()

if __name__ == '__main__':
    asyncio.run(seed_products())