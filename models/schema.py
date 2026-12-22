from pydantic import BaseModel, EmailStr
from typing import Optional, List


# ── Auth ──────────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    name: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UpdateProfileRequest(BaseModel):
    name: Optional[str] = None
    avatar_url: Optional[str] = None


class DeviceTokenRequest(BaseModel):
    token: str
    platform: str  # 'ios' | 'android'


# ── Onboarding ────────────────────────────────────────────────────────────────

class OnboardingRequest(BaseModel):
    # Body stats
    age: Optional[int] = None
    height_inches: Optional[int] = None
    weight_lbs: Optional[float] = None
    goal_weight_lbs: Optional[float] = None
    sex: Optional[str] = None

    # Goals
    primary_goal: Optional[str] = None
    fitness_level: Optional[str] = None
    plan_duration: Optional[int] = None
    days_per_week: Optional[int] = None
    session_minutes: Optional[int] = None
    pace: Optional[str] = None

    # Training
    training_location: Optional[str] = None
    cardio_preference: Optional[str] = None
    limitations: Optional[List[str]] = None

    # Diet
    diet_style: Optional[str] = None
    diet_restrictions: Optional[List[str]] = None

    # Equipment
    equipment: Optional[List[str]] = None

    # Notificaciones (Step 7 toggles)
    email_checkin: Optional[bool] = None
    reminders: Optional[bool] = None
    photo_checkin: Optional[bool] = None


# ── Nutrition ─────────────────────────────────────────────────────────────────

class MealEntryRequest(BaseModel):
    meal_type: Optional[str] = None   # 'breakfast' | 'lunch' | 'dinner' | 'snack'
    name: str
    calories: Optional[int] = None
    protein: Optional[int] = None
    carbs: Optional[int] = None
    fat: Optional[int] = None
    portion_grams: Optional[float] = None
    scan_method: Optional[str] = None  # 'camera' | 'barcode' | 'manual' | 'search'
    log_date: Optional[str] = None     # YYYY-MM-DD, defaults to today


class FoodScanRequest(BaseModel):
    image_base64: str


# ── Progress ──────────────────────────────────────────────────────────────────

class ProgressEntryRequest(BaseModel):
    date: Optional[str] = None
    weight_lbs: Optional[float] = None
    body_fat_pct: Optional[float] = None
    notes: Optional[str] = None


# ── Workout ───────────────────────────────────────────────────────────────────

class WorkoutSetLogRequest(BaseModel):
    exercise_id: str
    set_num: int
    reps: Optional[int] = None
    weight_lbs: Optional[float] = None
    completed: bool = False


class WorkoutLogRequest(BaseModel):
    plan_day_id: Optional[str] = None
    date: Optional[str] = None
    duration_min: Optional[int] = None
    completed: bool = False
    notes: Optional[str] = None
    sets: Optional[List[WorkoutSetLogRequest]] = None


# ── Chat ──────────────────────────────────────────────────────────────────────

class ChatMessageRequest(BaseModel):
    message: str
