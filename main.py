from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from core.db import DatabaseManager
from routes.auth import router as auth_router
from routes.onboarding import router as onboarding_router
from routes.plan import router as plan_router
from routes.workouts import router as workouts_router
from routes.nutrition import router as nutrition_router
from routes.progress import router as progress_router
from routes.coach import router as coach_router
from routes.subscription import router as subscription_router
from routes.settings import router as settings_router
from routes.billing import router as billing_router  

app = FastAPI(
    title="ArchieFit API",
    description="Backend for the ArchieFit AI fitness coaching app",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(onboarding_router)
app.include_router(plan_router)
app.include_router(workouts_router)
app.include_router(nutrition_router)
app.include_router(progress_router)
app.include_router(coach_router)
app.include_router(subscription_router)
app.include_router(settings_router)
app.include_router(billing_router)  


@app.on_event("startup")
async def startup_event():
    print("🚀 Starting ArchieFit backend...")
    await DatabaseManager.init_db()
    print("✅ Database ready")


@app.get("/")
async def index():
    return {"status": "ok", "app": "ArchieFit API", "version": "2.0.0"}


@app.get("/health")
async def health():
    return {"status": "healthy"}
