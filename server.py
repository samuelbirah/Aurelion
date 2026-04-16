from fastapi import FastAPI, APIRouter, HTTPException, Request, Response, Depends
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional
import uuid
from datetime import datetime, timezone, timedelta
import asyncio
import resend
import httpx
import urllib.parse
from fastapi.responses import RedirectResponse

# Import nos modules
from database import get_db, engine, Base
from models import User, UserSession, Product, Order

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# Resend configuration
resend.api_key = os.environ.get('RESEND_API_KEY', '')
SENDER_EMAIL = os.environ.get('SENDER_EMAIL', 'onboarding@resend.dev')
ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', 'samuelbiraheka@gmail.com')

# ============= GOOGLE OAUTH CONFIG =============
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET")
GOOGLE_REDIRECT_URI = os.environ.get("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/auth/google/callback")
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"

app = FastAPI()
api_router = APIRouter(prefix="/api")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

AUTHORIZED_ADMIN_EMAILS = [
    "samuelbiraheka@gmail.com",
    "birahekabarhigengasamuel4cg@gmail.com"
]

# ============= MODELS Pydantic =============
class UserOut(BaseModel):
    user_id: str
    email: str
    name: str
    picture: Optional[str] = None
    created_at: datetime

class ProductCreate(BaseModel):
    name: str
    price: float
    image: str
    stock: int

class ProductUpdate(BaseModel):
    name: Optional[str] = None
    price: Optional[float] = None
    image: Optional[str] = None
    stock: Optional[int] = None

class ProductOut(BaseModel):
    id: str
    name: str
    price: float
    image: str
    stock: int
    created_at: datetime

class OrderProduct(BaseModel):
    id: str
    name: str
    price: float
    quantity: int

class OrderCreate(BaseModel):
    client_name: str
    email: str
    phone: str
    address: str
    city: str
    products: List[OrderProduct]
    total: float

class OrderOut(BaseModel):
    id: str
    client_name: str
    email: Optional[str] = None
    phone: str
    address: str
    city: str
    products: List[dict]
    total: float
    created_at: datetime

class Stats(BaseModel):
    total_orders: int
    total_revenue: float
    popular_products: List[dict]

# ============= AUTH HELPERS =============
async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> Optional[UserOut]:
    session_token = None

    # 1. PRIORITÉ À L'EN-TÊTE AUTHORIZATION
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        session_token = auth_header.replace("Bearer ", "")

    # 2. Fallback sur le cookie si pas d'en-tête
    if not session_token:
        session_token = request.cookies.get("session_token")

    if not session_token:
        return None

    result = await db.execute(select(UserSession).where(UserSession.session_token == session_token))
    session = result.scalar_one_or_none()
    if not session:
        return None

    if session.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        await db.execute(delete(UserSession).where(UserSession.session_token == session_token))
        await db.commit()
        return None

    user_result = await db.execute(select(User).where(User.user_id == session.user_id))
    user = user_result.scalar_one_or_none()
    if not user:
        return None

    return UserOut(
        user_id=user.user_id,
        email=user.email,
        name=user.name,
        picture=user.picture,
        created_at=user.created_at
    )
async def require_admin(request: Request, db: AsyncSession = Depends(get_db)) -> UserOut:
    user = await get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    if user.email not in AUTHORIZED_ADMIN_EMAILS:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

# ============= AUTH ROUTES =============
@api_router.get("/auth/google/login")
async def google_login():
    """Redirige vers Google OAuth"""
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "consent"
    }
    url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"
    return RedirectResponse(url)

@api_router.get("/auth/google/callback")
async def google_callback(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Callback après authentification Google"""
    code = request.query_params.get("code")
    if not code:
        raise HTTPException(status_code=400, detail="Code manquant")

    # Échange du code contre un token
    async with httpx.AsyncClient() as client:
        token_response = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "redirect_uri": GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code"
            }
        )
        if token_response.status_code != 200:
            logger.error(f"Token exchange failed: {token_response.text}")
            raise HTTPException(status_code=400, detail="Échec de l'authentification Google")
        
        token_data = token_response.json()
        access_token = token_data["access_token"]

        # Récupération des infos utilisateur
        user_response = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"}
        )
        if user_response.status_code != 200:
            raise HTTPException(status_code=400, detail="Impossible de récupérer le profil Google")
        
        user_info = user_response.json()
        email = user_info["email"]
        name = user_info.get("name", "")
        picture = user_info.get("picture", "")

    # Vérification admin
    if email not in AUTHORIZED_ADMIN_EMAILS:
        # Redirection vers une page d'erreur ou message clair
        raise HTTPException(status_code=403, detail="Accès non autorisé. Seuls les administrateurs peuvent se connecter.")

    # Chercher/créer l'utilisateur en base
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if not user:
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        user = User(
            user_id=user_id,
            email=email,
            name=name,
            picture=picture
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
    else:
        user.name = name
        user.picture = picture
        await db.commit()
        await db.refresh(user)

    # Créer une session
    session_token = str(uuid.uuid4())
    expires_at = datetime.now(timezone.utc) + timedelta(days=7)
    user_session = UserSession(
        user_id=user.user_id,
        session_token=session_token,
        expires_at=expires_at
    )
    await db.execute(delete(UserSession).where(UserSession.user_id == user.user_id))
    db.add(user_session)
    await db.commit()

    # Définir le cookie
    # response.set_cookie(
    #     key="session_token",
    #     value=session_token,
    #     httponly=True,
    #     secure=False,  # Mettre True en production avec HTTPS
    #     samesite="lax",
    #     path="/",
    #     max_age=7*24*60*60
    # )

    # Supprimer tout ancien cookie session_token
    response.delete_cookie(key="session_token", path="/")

    # Rediriger vers la page admin
    frontend_url = os.environ.get("FRONTEND_URL", "http://localhost:3000")
    redirect_url = f"{frontend_url}/auth/callback#session_token={session_token}"
    return RedirectResponse(url=redirect_url, status_code=302)

@api_router.get("/auth/me")
async def get_me(request: Request, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user

@api_router.post("/auth/logout")
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    session_token = request.cookies.get("session_token")
    if session_token:
        await db.execute(delete(UserSession).where(UserSession.session_token == session_token))
        await db.commit()
    response.delete_cookie(key="session_token", path="/")
    return {"message": "Logged out successfully"}

# ============= PRODUCTS =============
@api_router.get("/products", response_model=List[ProductOut])
async def get_products(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product))
    products = result.scalars().all()
    return products

@api_router.get("/products/{product_id}", response_model=ProductOut)
async def get_product(product_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Produit non trouvé")
    return product

@api_router.post("/products", response_model=ProductOut)
async def create_product(input: ProductCreate, request: Request, db: AsyncSession = Depends(get_db)):
    await require_admin(request, db)
    product = Product(
        name=input.name,
        price=input.price,
        image=input.image,
        stock=input.stock
    )
    db.add(product)
    await db.commit()
    await db.refresh(product)
    return product

@api_router.put("/products/{product_id}", response_model=ProductOut)
async def update_product(product_id: str, input: ProductUpdate, request: Request, db: AsyncSession = Depends(get_db)):
    await require_admin(request, db)
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Produit non trouvé")

    if input.name is not None:
        product.name = input.name
    if input.price is not None:
        product.price = input.price
    if input.image is not None:
        product.image = input.image
    if input.stock is not None:
        product.stock = input.stock

    await db.commit()
    await db.refresh(product)
    return product

@api_router.delete("/products/{product_id}")
async def delete_product(product_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    await require_admin(request, db)
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Produit non trouvé")
    await db.delete(product)
    await db.commit()
    return {"message": "Produit supprimé"}

# ============= ORDERS =============
@api_router.get("/orders", response_model=List[OrderOut])
async def get_orders(request: Request, db: AsyncSession = Depends(get_db)):
    await require_admin(request, db)
    result = await db.execute(select(Order).order_by(Order.created_at.desc()))
    orders = result.scalars().all()
    return orders

@api_router.get("/orders/{order_id}", response_model=OrderOut)
async def get_order(order_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Commande non trouvée")
    return order

@api_router.post("/orders", response_model=OrderOut)
async def create_order(input: OrderCreate, db: AsyncSession = Depends(get_db)):
    order = Order(
        client_name=input.client_name,
        email=input.email,
        phone=input.phone,
        address=input.address,
        city=input.city,
        products=[p.dict() for p in input.products],
        total=input.total
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)

    # Envoyer email (asynchrone)
    try:
        await send_order_email(order)
    except Exception as e:
        logger.error(f"Failed to send email: {str(e)}")

    return order

# ============= STATS =============
@api_router.get("/admin/stats", response_model=Stats)
async def get_stats(request: Request, db: AsyncSession = Depends(get_db)):
    await require_admin(request, db)
    result = await db.execute(select(Order))
    orders = result.scalars().all()

    total_orders = len(orders)
    total_revenue = sum(o.total for o in orders)

    product_counts = {}
    for order in orders:
        for product in order.products:
            pid = product['id']
            if pid not in product_counts:
                product_counts[pid] = {'name': product['name'], 'quantity': 0}
            product_counts[pid]['quantity'] += product['quantity']

    popular = sorted(product_counts.values(), key=lambda x: x['quantity'], reverse=True)[:5]
    return Stats(total_orders=total_orders, total_revenue=total_revenue, popular_products=popular)

# ============= EMAIL (identique à l'original) =============
async def send_order_email(order: Order):
    if not resend.api_key:
        logger.warning("RESEND_API_KEY not configured, skipping email")
        return

    products_html = "".join([
        f"<tr><td style='padding:8px;border-bottom:1px solid #eee;'>{p['name']}</td>"
        f"<td style='padding:8px;border-bottom:1px solid #eee;text-align:center;'>{p['quantity']}</td>"
        f"<td style='padding:8px;border-bottom:1px solid #eee;text-align:right;'>{p['price'] * p['quantity']:.2f} €</td></tr>"
        for p in order.products
    ])

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"><title>Nouvelle commande AURÉLION</title></head>
    <body style="font-family: Arial, sans-serif; max-width:600px; margin:0 auto; padding:20px;">
        <div style="background:#0B0B0B; color:#D4AF37; padding:20px; text-align:center; border-radius:10px 10px 0 0;">
            <h1>AURÉLION</h1><p>Nouvelle commande reçue</p>
        </div>
        <div style="background:#f9f9f9; padding:30px; border-radius:0 0 10px 10px;">
            <h2>Commande #{order.id[:8]}</h2>
            <div style="background:white; padding:20px; border-radius:8px;">
                <h3>Informations client</h3>
                <p><strong>Nom :</strong> {order.client_name}</p>
                <p><strong>Email :</strong> {order.email}</p>
                <p><strong>Téléphone :</strong> {order.phone}</p>
                <p><strong>Adresse :</strong> {order.address}</p>
                <p><strong>Ville :</strong> {order.city}</p>
            </div>
            <div style="background:white; padding:20px; border-radius:8px;">
                <h3>Produits commandés</h3>
                <table style="width:100%; border-collapse:collapse;">
                    <thead><tr style="background:#0B0B0B; color:white;"><th>Produit</th><th>Qté</th><th>Prix</th></tr></thead>
                    <tbody>{products_html}</tbody>
                </table>
            </div>
            <div style="background:#D4AF37; color:#0B0B0B; padding:20px; text-align:center; border-radius:8px;">
                <h2>Total : {order.total:.2f} €</h2>
            </div>
            <p style="text-align:center; font-size:14px;">Commande passée le {order.created_at.strftime('%d/%m/%Y à %H:%M')}</p>
        </div>
    </body>
    </html>
    """
    params = {"from": SENDER_EMAIL, "to": [ADMIN_EMAIL], "subject": f"Nouvelle commande AURÉLION - {order.client_name}", "html": html_content}
    try:
        email = await asyncio.to_thread(resend.Emails.send, params)
        logger.info(f"Email sent: {email.get('id')}")
    except Exception as e:
        logger.error(f"Email failed: {e}")
        raise

# ============= LANCEMENT =============
app.include_router(api_router)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def init_db():
    async with engine.begin() as conn:
        # Créer toutes les tables
        await conn.run_sync(Base.metadata.create_all)

@app.on_event("shutdown")
async def shutdown():
    await engine.dispose()