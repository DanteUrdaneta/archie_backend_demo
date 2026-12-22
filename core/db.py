import logging

try:
    import asyncpg
except ImportError:
    asyncpg = None

from core.config import settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Initializes the ArchieFit schema on Supabase."""

    @classmethod
    async def init_db(cls):
        if asyncpg is None:
            logger.warning("asyncpg not installed.")
            return
        if not settings.DATABASE_URL:
            logger.warning("DATABASE_URL not set. Skipping schema creation.")
            return

        logger.info("Connecting to database...")
        try:
            conn = await asyncpg.connect(settings.DATABASE_URL, statement_cache_size=0)

            await conn.execute("""

            -- ── User Profiles (onboarding data lives here) ───────────────────
            CREATE TABLE IF NOT EXISTS user_profiles (
                id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id             UUID UNIQUE NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                -- Identity
                name                TEXT,
                avatar_url          TEXT,
                auth_provider       TEXT DEFAULT 'email',
                -- Body stats
                age                 INTEGER,
                height_inches       INTEGER,
                weight_lbs          NUMERIC(5,1),
                goal_weight_lbs     NUMERIC(5,1),
                sex                 TEXT,
                -- Goals & preferences
                primary_goal        TEXT,
                fitness_level       TEXT,
                plan_duration       INTEGER DEFAULT 60,
                days_per_week       INTEGER DEFAULT 4,
                session_minutes     INTEGER DEFAULT 60,
                pace                TEXT DEFAULT 'balanced',
                -- Training
                training_location   TEXT,
                cardio_preference   TEXT,
                limitations         JSONB DEFAULT '[]',
                -- Diet
                diet_style          TEXT,
                diet_restrictions   JSONB DEFAULT '[]',
                -- Equipment
                equipment           JSONB DEFAULT '[]',
                -- Macro targets (calculated at onboarding)
                target_calories     INTEGER,
                target_protein      INTEGER,
                target_carbs        INTEGER,
                target_fat          INTEGER,
                -- Onboarding state
                onboarding_completed    BOOLEAN DEFAULT false,
                onboarding_completed_at TIMESTAMPTZ,
                created_at          TIMESTAMPTZ DEFAULT now(),
                updated_at          TIMESTAMPTZ DEFAULT now()
            );

            -- ── Coach Profile (AI system prompt per user) ─────────────────────
            CREATE TABLE IF NOT EXISTS coach_profiles (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id         UUID UNIQUE NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                system_prompt   TEXT,
                plan_summary    TEXT,
                updated_at      TIMESTAMPTZ DEFAULT now()
            );

            -- ── Fitness Plans ─────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS fitness_plans (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id         UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                title           TEXT NOT NULL,
                program_type    TEXT,
                duration_days   INTEGER DEFAULT 60,
                start_date      DATE,
                end_date        DATE,
                is_active       BOOLEAN DEFAULT true,
                is_ai_generated BOOLEAN DEFAULT false,
                generated_at    TIMESTAMPTZ DEFAULT now()
            );

            -- ── Plan Weeks ────────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS plan_weeks (
                id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                plan_id     UUID NOT NULL REFERENCES fitness_plans(id) ON DELETE CASCADE,
                week_num    INTEGER NOT NULL
            );

            -- ── Plan Days ─────────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS plan_days (
                id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                week_id     UUID NOT NULL REFERENCES plan_weeks(id) ON DELETE CASCADE,
                day_num     INTEGER NOT NULL,
                day_type    TEXT,
                title       TEXT
            );

            -- ── Exercises ─────────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS exercises (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                day_id          UUID NOT NULL REFERENCES plan_days(id) ON DELETE CASCADE,
                order_num       INTEGER NOT NULL,
                name            TEXT NOT NULL,
                sets            INTEGER,
                reps_min        INTEGER,
                reps_max        INTEGER,
                rest_seconds    INTEGER,
                notes           TEXT
            );

            -- ── Workout Logs ──────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS workout_logs (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id         UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                plan_day_id     UUID REFERENCES plan_days(id),
                date            DATE NOT NULL DEFAULT CURRENT_DATE,
                duration_min    INTEGER,
                completed       BOOLEAN DEFAULT false,
                notes           TEXT,
                created_at      TIMESTAMPTZ DEFAULT now()
            );

            -- ── Workout Set Logs ──────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS workout_set_logs (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                workout_log_id  UUID NOT NULL REFERENCES workout_logs(id) ON DELETE CASCADE,
                exercise_id     UUID NOT NULL REFERENCES exercises(id),
                set_num         INTEGER NOT NULL,
                reps            INTEGER,
                weight_lbs      NUMERIC(6,1),
                completed       BOOLEAN DEFAULT false
            );

            -- ── Nutrition Logs (daily container) ──────────────────────────────
            CREATE TABLE IF NOT EXISTS nutrition_logs (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id         UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                date            DATE NOT NULL DEFAULT CURRENT_DATE,
                total_cals      INTEGER DEFAULT 0,
                total_protein   INTEGER DEFAULT 0,
                total_carbs     INTEGER DEFAULT 0,
                total_fat       INTEGER DEFAULT 0,
                updated_at      TIMESTAMPTZ DEFAULT now(),
                UNIQUE(user_id, date)
            );

            -- ── Meal Entries ──────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS meal_entries (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                log_id          UUID NOT NULL REFERENCES nutrition_logs(id) ON DELETE CASCADE,
                meal_type       TEXT,
                name            TEXT NOT NULL,
                calories        INTEGER,
                protein         INTEGER,
                carbs           INTEGER,
                fat             INTEGER,
                portion_grams   NUMERIC(6,1),
                scan_method     TEXT,
                ai_confidence   NUMERIC(3,2),
                logged_at       TIMESTAMPTZ DEFAULT now()
            );

            -- ── Progress Entries ──────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS progress_entries (
                id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id         UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                date            DATE NOT NULL DEFAULT CURRENT_DATE,
                weight_lbs      NUMERIC(5,1),
                body_fat_pct    NUMERIC(4,1),
                front_photo_url TEXT,
                back_photo_url  TEXT,
                side_photo_url  TEXT,
                ai_analysis     TEXT,
                notes           TEXT,
                created_at      TIMESTAMPTZ DEFAULT now()
            );

            -- ── Chat Messages ─────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS chat_messages (
                id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id     UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content     TEXT NOT NULL,
                tokens_in   INTEGER,
                tokens_out  INTEGER,
                created_at  TIMESTAMPTZ DEFAULT now()
            );

            -- ── Subscriptions ─────────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS subscriptions (
                id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id                 UUID UNIQUE NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                status                  TEXT NOT NULL DEFAULT 'free',
                plan                    TEXT,
                trial_start_at          TIMESTAMPTZ,
                trial_end_at            TIMESTAMPTZ,
                current_period_end      TIMESTAMPTZ,
                revenue_cat_id          TEXT,
                stripe_customer_id      TEXT,
                stripe_sub_id           TEXT,
                updated_at              TIMESTAMPTZ DEFAULT now()
            );

            -- ── Device Tokens (push notifications) ────────────────────────────
            CREATE TABLE IF NOT EXISTS device_tokens (
                id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id     UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                token       TEXT UNIQUE NOT NULL,
                platform    TEXT NOT NULL,
                created_at  TIMESTAMPTZ DEFAULT now()
            );

            -- ── Workout Streaks ───────────────────────────────────────────────
            CREATE TABLE IF NOT EXISTS user_streaks (
                id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id             UUID UNIQUE NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                current_streak      INTEGER DEFAULT 0,
                longest_streak      INTEGER DEFAULT 0,
                last_active_date    DATE,
                updated_at          TIMESTAMPTZ DEFAULT now()
            );

            -- ── Indexes ───────────────────────────────────────────────────────
            CREATE INDEX IF NOT EXISTS idx_workout_logs_user ON workout_logs(user_id, date DESC);
            CREATE INDEX IF NOT EXISTS idx_nutrition_logs_user ON nutrition_logs(user_id, date DESC);
            CREATE INDEX IF NOT EXISTS idx_meal_entries_log ON meal_entries(log_id, logged_at DESC);
            CREATE INDEX IF NOT EXISTS idx_progress_entries_user ON progress_entries(user_id, date DESC);
            CREATE INDEX IF NOT EXISTS idx_chat_messages_user ON chat_messages(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_exercises_day ON exercises(day_id, order_num);
            CREATE INDEX IF NOT EXISTS idx_plan_days_week ON plan_days(week_id, day_num);
            CREATE INDEX IF NOT EXISTS idx_plan_weeks_plan ON plan_weeks(plan_id, week_num);
            CREATE INDEX IF NOT EXISTS idx_fitness_plans_user ON fitness_plans(user_id, is_active);

            -- ── Trigger: auto-init on signup ──────────────────────────────────
            CREATE OR REPLACE FUNCTION handle_new_user()
            RETURNS TRIGGER AS $$
            BEGIN
                INSERT INTO public.user_profiles (user_id, name)
                VALUES (NEW.id, NEW.raw_user_meta_data->>'full_name')
                ON CONFLICT DO NOTHING;

                INSERT INTO public.subscriptions (user_id, status)
                VALUES (NEW.id, 'free')
                ON CONFLICT DO NOTHING;

                INSERT INTO public.user_streaks (user_id)
                VALUES (NEW.id)
                ON CONFLICT DO NOTHING;

                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql SECURITY DEFINER;

            DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
            CREATE TRIGGER on_auth_user_created
                AFTER INSERT ON auth.users
                FOR EACH ROW EXECUTE FUNCTION handle_new_user();

            -- The backend uses the service role; clients get no direct table access
            ALTER TABLE user_profiles ENABLE ROW LEVEL SECURITY;
            ALTER TABLE coach_profiles ENABLE ROW LEVEL SECURITY;
            ALTER TABLE fitness_plans ENABLE ROW LEVEL SECURITY;
            ALTER TABLE plan_weeks ENABLE ROW LEVEL SECURITY;
            ALTER TABLE plan_days ENABLE ROW LEVEL SECURITY;
            ALTER TABLE exercises ENABLE ROW LEVEL SECURITY;
            ALTER TABLE workout_logs ENABLE ROW LEVEL SECURITY;
            ALTER TABLE workout_set_logs ENABLE ROW LEVEL SECURITY;
            ALTER TABLE nutrition_logs ENABLE ROW LEVEL SECURITY;
            ALTER TABLE meal_entries ENABLE ROW LEVEL SECURITY;
            ALTER TABLE progress_entries ENABLE ROW LEVEL SECURITY;
            ALTER TABLE chat_messages ENABLE ROW LEVEL SECURITY;
            ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;
            ALTER TABLE device_tokens ENABLE ROW LEVEL SECURITY;
            ALTER TABLE user_streaks ENABLE ROW LEVEL SECURITY;

            """)

            logger.info("ArchieFit v2 schema initialized.")
            await conn.close()

        except Exception as e:
            logger.error(f"Schema init error: {e}")