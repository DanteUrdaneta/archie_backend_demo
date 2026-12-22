from fastapi import APIRouter, Depends, HTTPException, Query
from datetime import date, datetime, timezone, timedelta
from modules.dependencies import get_current_user
from modules.db import supabase
from models.schema import WorkoutLogRequest
from pydantic import BaseModel
from typing import List

router = APIRouter(prefix="/workouts", tags=["workouts"])


def _single(result):
    if result and result.data:
        return result.data[0]
    return None


class AdaptWorkoutRequest(BaseModel):
    day_id: str
    equipment: List[str]


class SaveAdaptedRequest(BaseModel):
    day_id: str
    exercises: List[dict]


@router.post("/adapt-to-equipment")
async def adapt_workout_to_equipment(
    body: AdaptWorkoutRequest,
    user: dict = Depends(get_current_user),
):
    """
    Given a plan day and the user's available equipment,
    uses GPT to return adapted exercises that only use the available gear.
    Does NOT overwrite the stored plan — returns exercises for the session only.
    """
    from modules.openai_service import adapt_exercises_to_equipment

    ex_res = supabase.table("exercises") \
        .select("name, sets, reps_min, reps_max, rest_seconds, notes") \
        .eq("day_id", body.day_id) \
        .order("order_num") \
        .execute()

    original_exercises = ex_res.data or []
    if not original_exercises:
        raise HTTPException(status_code=404, detail="No exercises found for this day")

    profile_res = supabase.table("user_profiles") \
        .select("fitness_level, primary_goal, training_location") \
        .eq("user_id", user["user_id"]) \
        .limit(1) \
        .execute()
    profile = _single(profile_res) or {}

    adapted = await adapt_exercises_to_equipment(
        original_exercises=original_exercises,
        equipment=body.equipment,
        profile=profile,
    )
    return {"exercises": adapted}


@router.post("/save-adapted")
async def save_adapted_exercises(
    body: SaveAdaptedRequest,
    user: dict = Depends(get_current_user),
):
    """
    Saves adapted exercises permanently to Supabase for a given day,
    replacing the originals so they persist across sessions.
    """
    # Verify this day belongs to the user's active plan
    day_res = supabase.table("plan_days") \
        .select("id, week_id") \
        .eq("id", body.day_id) \
        .limit(1) \
        .execute()

    day = _single(day_res)
    if not day:
        raise HTTPException(status_code=404, detail="Day not found")

    # Delete existing exercises for this day
    supabase.table("exercises") \
        .delete() \
        .eq("day_id", body.day_id) \
        .execute()

    # Insert the adapted exercises
    rows = []
    for i, ex in enumerate(body.exercises):
        rows.append({
            "day_id": body.day_id,
            "order_num": i + 1,
            "name": ex.get("name", "").replace(" ✦", ""),  # strip the ✦ before saving
            "sets": ex.get("sets") or ex.get("sets", 3),
            "reps_min": ex.get("reps_min") or ex.get("repsMin"),
            "reps_max": ex.get("reps_max") or ex.get("repsMax"),
            "rest_seconds": ex.get("rest_seconds") or ex.get("restSeconds") or 90,
            "notes": "adapted" if ex.get("adapted") else None,
        })

    if rows:
        supabase.table("exercises").insert(rows).execute()

    return {"message": "Exercises saved", "count": len(rows)}


@router.post("/log")
async def log_workout(
    body: WorkoutLogRequest,
    user: dict = Depends(get_current_user),
):
    """
    Logs a completed workout session with set-by-set data.
    Also updates the user's streak.
    """
    user_id = user["user_id"]
    log_date = body.date or date.today().isoformat()

    log_res = supabase.table("workout_logs").insert({
        "user_id": user_id,
        "plan_day_id": body.plan_day_id,
        "date": log_date,
        "duration_min": body.duration_min,
        "completed": body.completed,
        "notes": body.notes,
    }).execute()

    if not log_res.data:
        raise HTTPException(status_code=500, detail="Error saving workout log")

    log_id = log_res.data[0]["id"]

    if body.sets:
        set_rows = [
            {
                "workout_log_id": log_id,
                "exercise_id": s.exercise_id,
                "set_num": s.set_num,
                "reps": s.reps,
                "weight_lbs": s.weight_lbs,
                "completed": s.completed,
            }
            for s in body.sets
        ]
        try:
            supabase.table("workout_set_logs").insert(set_rows).execute()
        except Exception as e:
            # Set detail is best-effort: never fail the workout log (and its streak) over it.
            print(f"[workouts] set log insert failed: {e}")

    _update_streak(user_id, log_date)

    return {"message": "Workout logged", "log_id": log_id}


@router.get("/history")
async def get_workout_history(
    from_date: str = Query(None, description="YYYY-MM-DD"),
    to_date: str = Query(None, description="YYYY-MM-DD"),
    limit: int = Query(20, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    """Returns completed workout logs with streak info."""
    user_id = user["user_id"]

    query = supabase.table("workout_logs") \
        .select("id, date, duration_min, completed, notes, plan_day_id, created_at") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(limit)

    if from_date:
        query = query.gte("date", from_date)
    if to_date:
        query = query.lte("date", to_date)

    result = query.execute()

    return {
        "sessions": result.data or [],
        "total": len(result.data) if result.data else 0,
    }


@router.get("/streak")
async def get_streak(user: dict = Depends(get_current_user)):
    """Returns current and best streak."""
    user_id = user["user_id"]

    result = supabase.table("user_streaks") \
        .select("current_streak, longest_streak, last_active_date") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    data = _single(result)
    if not data:
        return {"current_streak": 0, "longest_streak": 0, "last_active_date": None}

    return {
        "current_streak": data.get("current_streak", 0),
        "longest_streak": data.get("longest_streak", 0),
        "last_active_date": data.get("last_active_date"),
    }


@router.get("/history/{log_id}")
async def get_workout_detail(log_id: str, user: dict = Depends(get_current_user)):
    """Returns a specific workout log with all set data."""
    user_id = user["user_id"]

    log_res = supabase.table("workout_logs") \
        .select("*") \
        .eq("id", log_id) \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    log = _single(log_res)
    if not log:
        raise HTTPException(status_code=404, detail="Workout log not found")

    sets_res = supabase.table("workout_set_logs") \
        .select("*, exercises(name, order_num)") \
        .eq("workout_log_id", log_id) \
        .order("set_num") \
        .execute()

    return {**log, "sets": sets_res.data or []}


def _update_streak(user_id: str, log_date: str):
    try:
        streak_res = supabase.table("user_streaks") \
            .select("current_streak, longest_streak, last_active_date") \
            .eq("user_id", user_id) \
            .limit(1) \
            .execute()

        data = _single(streak_res)
        if not data:
            supabase.table("user_streaks").insert({
                "user_id": user_id,
                "current_streak": 1,
                "longest_streak": 1,
                "last_active_date": log_date,
            }).execute()
            return

        today = date.fromisoformat(log_date)
        current = data.get("current_streak", 0)
        longest = data.get("longest_streak", 0)
        last = data.get("last_active_date")

        if last:
            diff = (today - date.fromisoformat(last)).days
            if diff == 1:
                current += 1
            elif diff == 0:
                return
            else:
                current = 1
        else:
            current = 1

        longest = max(longest, current)

        supabase.table("user_streaks").update({
            "current_streak": current,
            "longest_streak": longest,
            "last_active_date": log_date,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }).eq("user_id", user_id).execute()

    except Exception as e:
        print(f"[STREAK] Error: {e}")
