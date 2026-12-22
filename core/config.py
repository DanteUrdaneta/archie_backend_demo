from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # ── Supabase ──────────────────────────────────────────────────────────────
    SUPABASE_URL: str
    SUPABASE_ANON_KEY: str
    SUPABASE_SERVICE_ROLE_KEY: str
    SUPABASE_JWT_SECRET: str
    SUPABASE_JWT_PUBLIC_KEY: str | None = None
    DATABASE_URL: str | None = None

    # ── OpenAI ────────────────────────────────────────────────────────────────
    OPENAI_API_KEY: str | None = None

    # ── Stripe ────────────────────────────────────────────────────────────────
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_PRICE_ID: str = ""
    APP_URL: str = "https://app.example.com"

    class Config:
        env_file = ".env"


settings = Settings()