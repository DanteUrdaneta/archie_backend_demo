from fastapi import APIRouter, Depends, HTTPException, Query
from datetime import date, datetime, timezone
from modules.dependencies import get_current_user
from modules.db import supabase
from models.schema import ProgressEntryRequest

router = APIRouter(prefix="/progress", tags=["progress"])


def _single(result):
    if result and result.data:
        return result.data[0]
    return None


@router.post("/entry")
async def log_progress(
    body: ProgressEntryRequest,
    user: dict = Depends(get_current_user),
):
    """Logs a body progress entry (weight, body fat, photos, notes)."""
    user_id = user["user_id"]
    entry_date = body.date or date.today().isoformat()

    entry_res = supabase.table("progress_entries").insert({
        "user_id": user_id,
        "date": entry_date,
        "weight_lbs": body.weight_lbs,
        "body_fat_pct": body.body_fat_pct,
        "notes": body.notes,
    }).execute()

    if not entry_res.data:
        raise HTTPException(status_code=500, detail="Error saving progress entry")

    return {"message": "Progress logged", "entry": entry_res.data[0]}


@router.get("/history")
async def get_progress_history(
    limit: int = Query(30, ge=1, le=365),
    user: dict = Depends(get_current_user),
):
    """Returns body measurement history (weight, body fat) over time."""
    user_id = user["user_id"]

    result = supabase.table("progress_entries") \
        .select("id, date, weight_lbs, body_fat_pct, notes, created_at") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(limit) \
        .execute()

    return {"entries": result.data or []}


@router.get("/hub")
async def get_progress_hub(user: dict = Depends(get_current_user)):
    """
    Single endpoint for the Progress screen.
    Returns: streak, recent sessions, weight history, macro history, plan progress.
    """
    user_id = user["user_id"]

    # Streak
    streak_res = supabase.table("user_streaks") \
        .select("current_streak, longest_streak, last_active_date") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    # Last 10 workout sessions
    sessions_res = supabase.table("workout_logs") \
        .select("id, date, duration_min, completed") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(10) \
        .execute()

    # Last 12 weeks of weight entries
    weight_res = supabase.table("progress_entries") \
        .select("date, weight_lbs, body_fat_pct") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(12) \
        .execute()

    # Last 30 days of calories
    nutrition_res = supabase.table("nutrition_logs") \
        .select("date, total_cals, total_protein, total_carbs, total_fat") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(30) \
        .execute()

    # Active plan progress
    plan_res = supabase.table("fitness_plans") \
        .select("title, duration_days, start_date, end_date") \
        .eq("user_id", user_id) \
        .eq("is_active", True) \
        .limit(1) \
        .execute()

    plan = _single(plan_res)
    plan_progress = None
    if plan and plan.get("start_date"):
        start = date.fromisoformat(plan["start_date"])
        today = date.today()
        days_done = max(0, (today - start).days)
        days_total = plan.get("duration_days", 60)
        plan_progress = {
            "title": plan["title"],
            "days_done": min(days_done, days_total),
            "days_total": days_total,
            "pct_complete": round(min(days_done / days_total * 100, 100), 1),
        }

    # Workouts completed this week
    today = date.today()
    week_start = today.strftime("%Y-%m-%d") if today.weekday() == 0 else (
        today.replace(day=today.day - today.weekday())
    ).isoformat()

    week_sessions_res = supabase.table("workout_logs") \
        .select("id", count="exact") \
        .eq("user_id", user_id) \
        .eq("completed", True) \
        .gte("date", week_start) \
        .execute()

    return {
        "streak": _single(streak_res) or {"current_streak": 0, "longest_streak": 0},
        "recent_sessions": sessions_res.data or [],
        "weight_history": list(reversed(weight_res.data or [])),
        "nutrition_history": list(reversed(nutrition_res.data or [])),
        "plan_progress": plan_progress,
        "workouts_this_week": week_sessions_res.count or 0,
    }
