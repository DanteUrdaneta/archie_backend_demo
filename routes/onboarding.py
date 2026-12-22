from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from datetime import datetime, timezone, timedelta
from modules.dependencies import get_current_user
from modules.db import supabase
from modules.macros import calculate_macros
from models.schema import OnboardingRequest
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


def _single(result):
    if result and result.data:
        return result.data[0]
    return None


@router.get("/")
async def get_onboarding(user: dict = Depends(get_current_user)):
    """Returns the user's current onboarding/profile data."""
    user_id = user["user_id"]

    result = supabase.table("user_profiles") \
        .select("*") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    data = _single(result)
    if not data:
        raise HTTPException(status_code=404, detail="Profile not found")

    return data


@router.put("/")
async def update_onboarding(
    body: OnboardingRequest,
    user: dict = Depends(get_current_user),
):
    """
    Saves questionnaire answers step by step.
    Can be called partially (one step at a time) or all at once.
    """
    user_id = user["user_id"]

    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to update")

    updates["updated_at"] = datetime.now(timezone.utc).isoformat()

    result = supabase.table("user_profiles") \
        .upsert({"user_id": user_id, **updates}, on_conflict="user_id") \
        .execute()

    if not result.data:
        raise HTTPException(status_code=500, detail="Error saving onboarding data")

    return {"message": "Onboarding updated", "data": result.data[0]}


@router.post("/complete")
async def complete_onboarding(
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
):
    """
    The main onboarding completion endpoint. Does in order:
    1. Fetches the user profile
    2. Calculates macro targets (Mifflin-St Jeor)
    3. Saves macro targets to user_profiles
    4. Marks onboarding as completed
    5. Starts free trial (7 days)
    6. Triggers background AI plan generation
    Returns immediately with macro targets. Plan is generated in background.
    """
    user_id = user["user_id"]

    # 1. Fetch full profile
    profile_res = supabase.table("user_profiles") \
        .select("*") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    profile = _single(profile_res)
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found. Complete onboarding form first.")

    # 2. Calculate macros
    try:
        macros = calculate_macros(
            weight_lbs=float(profile.get("weight_lbs") or 170),
            height_inches=float(profile.get("height_inches") or 70),
            age=int(profile.get("age") or 25),
            sex=profile.get("sex") or "male",
            fitness_level=profile.get("fitness_level") or "beginner",
            primary_goal=profile.get("primary_goal") or "Build Lean Muscle",
            pace=profile.get("pace") or "balanced",
        )
    except Exception as e:
        logger.error(f"Macro calculation error: {e}")
        macros = {
            "target_calories": 2400,
            "target_protein": 170,
            "target_carbs": 260,
            "target_fat": 60,
        }

    # 3 & 4. Save macros + mark onboarding complete
    now = datetime.now(timezone.utc).isoformat()
    supabase.table("user_profiles").update({
        **macros,
        "onboarding_completed": True,
        "onboarding_completed_at": now,
        "updated_at": now,
    }).eq("user_id", user_id).execute()

    # 5. Crear registro de suscripción en free (el trial lo activa Stripe al pagar)
    existing = supabase.table("subscriptions").select("id").eq("user_id", user_id).execute()
    if not existing.data:
        supabase.table("subscriptions").insert({
            "user_id": user_id,
            "status": "free",
            "updated_at": now,
        }).execute()

    # 6. Trigger AI plan generation in background
    background_tasks.add_task(_generate_plan_background, user_id, profile, macros)

    return {
        "message": "Onboarding complete! Your plan is being generated.",
        "macros": macros,
        "plan_generating": True,
    }


async def _generate_plan_background(user_id: str, profile: dict, macros: dict):
    """Background task: calls GPT-4o to generate workout plan + coach system prompt."""
    try:
        from modules.openai_service import generate_workout_plan, generate_coach_system_prompt
        from datetime import date

        logger.info(f"[PLAN GEN] Starting for user {user_id}")

        # Generate workout plan
        plan_data = await generate_workout_plan(profile)

        title        = plan_data.get("title", "Custom Plan")
        program_type = plan_data.get("programType", "custom")
        duration     = profile.get("plan_duration", 60)

        start_date = date.today()
        end_date   = start_date + timedelta(days=duration)

        # Save fitness plan
        plan_res = supabase.table("fitness_plans").insert({
            "user_id":        user_id,
            "title":          title,
            "program_type":   program_type,
            "duration_days":  duration,
            "start_date":     start_date.isoformat(),
            "end_date":       end_date.isoformat(),
            "is_active":      True,
            "is_ai_generated": True,
        }).execute()

        if not plan_res.data:
            logger.error("[PLAN GEN] Failed to save fitness plan")
            return

        plan_id = plan_res.data[0]["id"]

        # Save weeks → days → exercises
        for week_data in plan_data.get("weeks", []):
            week_res = supabase.table("plan_weeks").insert({
                "plan_id":    plan_id,
                "week_num":   week_data["weekNum"],
                # ── Progression phase fields ──────────────────────────────
                "phase":      week_data.get("phase", 1),
                "phase_name": week_data.get("phaseName", "Foundation"),
            }).execute()

            if not week_res.data:
                continue

            week_id = week_res.data[0]["id"]

            for day_data in week_data.get("days", []):
                day_res = supabase.table("plan_days").insert({
                    "week_id":  week_id,
                    "day_num":  day_data["dayNum"],
                    "day_type": day_data.get("dayType", ""),
                    "title":    day_data.get("title", ""),
                }).execute()

                if not day_res.data:
                    continue

                day_id = day_res.data[0]["id"]

                exercises = [
                    {
                        "day_id":       day_id,
                        "order_num":    ex["orderNum"],
                        "name":         ex["name"],
                        "sets":         ex.get("sets"),
                        "reps_min":     ex.get("repsMin"),
                        "reps_max":     ex.get("repsMax"),
                        "rest_seconds": ex.get("restSeconds"),
                        "notes":        ex.get("notes"),
                    }
                    for ex in day_data.get("exercises", [])
                ]

                if exercises:
                    supabase.table("exercises").insert(exercises).execute()

        # Generate coach system prompt
        coach_prompt = generate_coach_system_prompt(profile, macros, title)

        plan_summary = (
            f"{title} — {profile.get('days_per_week', 4)} days/week, "
            f"{duration} days. Goal: {profile.get('primary_goal', 'Fitness')}."
        )

        supabase.table("coach_profiles").upsert({
            "user_id":      user_id,
            "system_prompt": coach_prompt,
            "plan_summary": plan_summary,
            "updated_at":   datetime.now(timezone.utc).isoformat(),
        }).execute()

        logger.info(f"[PLAN GEN] Complete for user {user_id} — plan: {title}")

    except Exception as e:
        logger.error(f"[PLAN GEN] Error for user {user_id}: {e}")
