from fastapi import APIRouter, Depends, HTTPException, Query
from datetime import date, datetime, timedelta
from modules.dependencies import get_current_user
from modules.db import supabase

router = APIRouter(prefix="/plan", tags=["plan"])


def _single(result):
    if result and result.data:
        return result.data[0]
    return None


@router.get("/current")
async def get_current_plan(user: dict = Depends(get_current_user)):
    """
    Returns the user's active fitness plan with all weeks, days, and exercises.
    Also includes current week/day calculated from start_date.
    """
    user_id = user["user_id"]

    plan_res = supabase.table("fitness_plans") \
        .select("*") \
        .eq("user_id", user_id) \
        .eq("is_active", True) \
        .limit(1) \
        .execute()

    plan = _single(plan_res)
    if not plan:
        return {"plan": None, "message": "No active plan. Complete onboarding to generate your plan."}

    # Calculate current week/day
    start = date.fromisoformat(plan["start_date"]) if plan.get("start_date") else date.today()
    today = date.today()
    days_elapsed = (today - start).days
    current_week = min((days_elapsed // 7) + 1, plan.get("duration_days", 60) // 7)
    current_day_of_week = (days_elapsed % 7) + 1

    # Fetch weeks + days + exercises
    weeks_res = supabase.table("plan_weeks") \
        .select("id, week_num") \
        .eq("plan_id", plan["id"]) \
        .order("week_num") \
        .execute()

    weeks = []
    for week in (weeks_res.data or []):
        days_res = supabase.table("plan_days") \
            .select("id, day_num, day_type, title") \
            .eq("week_id", week["id"]) \
            .order("day_num") \
            .execute()

        days = []
        for day in (days_res.data or []):
            ex_res = supabase.table("exercises") \
                .select("id, order_num, name, sets, reps_min, reps_max, rest_seconds, notes") \
                .eq("day_id", day["id"]) \
                .order("order_num") \
                .execute()

            days.append({**day, "exercises": ex_res.data or []})

        weeks.append({**week, "days": days})

    return {
        "plan": {**plan, "weeks": weeks},
        "current_week": current_week,
        "current_day_of_week": current_day_of_week,
        "days_elapsed": days_elapsed,
    }


@router.get("/day/{target_date}")
async def get_day_plan(
    target_date: str,
    user: dict = Depends(get_current_user),
):
    """
    Returns the scheduled workout for a specific date (YYYY-MM-DD).
    Also shows whether a WorkoutLog exists for that day.
    """
    user_id = user["user_id"]

    plan_res = supabase.table("fitness_plans") \
        .select("id, start_date, duration_days") \
        .eq("user_id", user_id) \
        .eq("is_active", True) \
        .limit(1) \
        .execute()

    plan = _single(plan_res)
    if not plan:
        raise HTTPException(status_code=404, detail="No active plan found")

    try:
        target = date.fromisoformat(target_date)
        start = date.fromisoformat(plan["start_date"])
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD")

    days_elapsed = (target - start).days
    if days_elapsed < 0:
        raise HTTPException(status_code=400, detail="Date is before plan start date")

    week_num = (days_elapsed // 7) + 1
    day_num = (days_elapsed % 7) + 1

    week_res = supabase.table("plan_weeks") \
        .select("id") \
        .eq("plan_id", plan["id"]) \
        .eq("week_num", week_num) \
        .limit(1) \
        .execute()

    week = _single(week_res)
    if not week:
        return {"day": None, "message": "Rest day or plan ended"}

    day_res = supabase.table("plan_days") \
        .select("*") \
        .eq("week_id", week["id"]) \
        .eq("day_num", day_num) \
        .limit(1) \
        .execute()

    day = _single(day_res)
    if not day:
        return {"day": None, "message": "Rest day"}

    ex_res = supabase.table("exercises") \
        .select("*") \
        .eq("day_id", day["id"]) \
        .order("order_num") \
        .execute()

    # Check if workout was logged for this day
    log_res = supabase.table("workout_logs") \
        .select("id, completed, duration_min") \
        .eq("user_id", user_id) \
        .eq("date", target_date) \
        .limit(1) \
        .execute()

    return {
        "date": target_date,
        "week_num": week_num,
        "day_num": day_num,
        "day": {**day, "exercises": ex_res.data or []},
        "workout_log": _single(log_res),
    }
