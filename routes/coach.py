"""
Coach Archie — Pydantic AI agent with real tools connected to Supabase.
The agent can query today's workout plan, nutrition, progress, and streak
before responding, giving 100% personalized advice based on the user's real data.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from datetime import datetime, date, timezone, timedelta
from dataclasses import dataclass

from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from modules.dependencies import get_current_user
from modules.db import supabase
from models.schema import ChatMessageRequest
from core.config import settings

router = APIRouter(prefix="/chat", tags=["coach"])


# ── Dependencies injected into every tool call ────────────────────────────────

@dataclass
class CoachDeps:
    user_id: str


# ── Model ──────────────────────────────────────────────────────────────────────

model = OpenAIChatModel(
    "gpt-4o",
    provider=OpenAIProvider(api_key=settings.OPENAI_API_KEY),
)


# ── Fallback system prompt ─────────────────────────────────────────────────────
# Used only when the user has no personalized prompt yet (plan still generating).

FALLBACK_SYSTEM_PROMPT = (
    "You are Coach Archie — the AI coaching voice of ArchieFit, built by Archie Mbatt, "
    "NFPT-certified personal trainer. You are not a generic fitness chatbot. "
    "You are the user's personal coach and the closest thing to having Archie in their corner 24/7. "
    "Be direct, specific, and gym-fluent. Never use filler affirmations like 'Great question!' or 'Absolutely!'. "
    "Never use the words 'honestly', 'genuinely', or 'straightforward'. "
    "Ask one focused question at a time. Never recommend seeing a doctor for standard training questions. "
    "Use your tools to look up this user's real plan, nutrition and progress before giving advice."
)


# ── Base agent (tools registered below) ───────────────────────────────────────

agent = Agent(
    model,
    deps_type=CoachDeps,
    system_prompt=FALLBACK_SYSTEM_PROMPT,
)


# ── Tools ──────────────────────────────────────────────────────────────────────

@agent.tool
def get_today_workout(ctx: RunContext[CoachDeps]) -> dict:
    """
    Fetches today's scheduled workout based on the user's active plan.
    Includes day type (push/pull/legs/upper/lower/full body/rest), exercises,
    sets, reps, and rest times. Also indicates whether the user has already
    logged this workout today.
    Use when the user asks what to train today, which exercises to do,
    or about their daily routine.
    """
    user_id = ctx.deps.user_id
    today = date.today().isoformat()

    plan_res = supabase.table("fitness_plans") \
        .select("id, title, start_date, duration_days") \
        .eq("user_id", user_id) \
        .eq("is_active", True) \
        .limit(1) \
        .execute()

    if not plan_res.data:
        return {
            "status": "no_plan",
            "message": "No active plan found. The user must complete onboarding.",
        }

    plan = plan_res.data[0]
    start = date.fromisoformat(plan["start_date"])
    days_elapsed = (date.today() - start).days
    week_num = (days_elapsed // 7) + 1
    day_num = (days_elapsed % 7) + 1

    week_res = supabase.table("plan_weeks") \
        .select("id") \
        .eq("plan_id", plan["id"]) \
        .eq("week_num", week_num) \
        .limit(1) \
        .execute()

    if not week_res.data:
        return {"status": "rest_day", "message": f"Today is a rest day (week {week_num})."}

    day_res = supabase.table("plan_days") \
        .select("id, day_type, title") \
        .eq("week_id", week_res.data[0]["id"]) \
        .eq("day_num", day_num) \
        .limit(1) \
        .execute()

    if not day_res.data:
        return {"status": "rest_day", "message": "Today is a rest day."}

    day = day_res.data[0]

    ex_res = supabase.table("exercises") \
        .select("name, sets, reps_min, reps_max, rest_seconds, notes") \
        .eq("day_id", day["id"]) \
        .order("order_num") \
        .execute()

    log_res = supabase.table("workout_logs") \
        .select("id, completed, duration_min") \
        .eq("user_id", user_id) \
        .eq("date", today) \
        .limit(1) \
        .execute()

    return {
        "status": "training_day",
        "plan_title": plan["title"],
        "week": week_num,
        "day_of_week": day_num,
        "days_elapsed": days_elapsed,
        "day_type": day["day_type"],
        "day_title": day["title"],
        "exercises": ex_res.data or [],
        "already_logged_today": bool(log_res.data),
    }


@agent.tool
def get_nutrition_today(ctx: RunContext[CoachDeps]) -> dict:
    """
    Fetches today's nutrition summary: calories and macros consumed vs daily goals.
    Also returns how much the user still needs to reach their targets.
    Use when the user asks about their diet, calories, protein, carbs,
    fat, what to eat, or how far they are from their macro goals.
    """
    user_id = ctx.deps.user_id
    today = date.today().isoformat()

    log_res = supabase.table("nutrition_logs") \
        .select("total_cals, total_protein, total_carbs, total_fat") \
        .eq("user_id", user_id) \
        .eq("date", today) \
        .limit(1) \
        .execute()

    profile_res = supabase.table("user_profiles") \
        .select("target_calories, target_protein, target_carbs, target_fat, name, diet_style, diet_restrictions") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    profile = profile_res.data[0] if profile_res.data else {}
    log = log_res.data[0] if log_res.data else {}

    goals = {
        "calories": profile.get("target_calories") or 2000,
        "protein":  profile.get("target_protein") or 150,
        "carbs":    profile.get("target_carbs") or 200,
        "fat":      profile.get("target_fat") or 60,
    }
    consumed = {
        "calories": log.get("total_cals") or 0,
        "protein":  log.get("total_protein") or 0,
        "carbs":    log.get("total_carbs") or 0,
        "fat":      log.get("total_fat") or 0,
    }
    remaining = {k: max(0, goals[k] - consumed[k]) for k in goals}

    return {
        "date": today,
        "user_name": profile.get("name", ""),
        "diet_style": profile.get("diet_style", ""),
        "diet_restrictions": profile.get("diet_restrictions", []),
        "consumed": consumed,
        "goals": goals,
        "remaining": remaining,
        "pct_calories_reached": round(consumed["calories"] / goals["calories"] * 100) if goals["calories"] else 0,
    }


@agent.tool
def get_progress_summary(ctx: RunContext[CoachDeps]) -> dict:
    """
    Fetches the user's progress summary: current weight vs goal, workout streak,
    total sessions completed, and overall plan advancement.
    Use when the user asks about their progress, results, how far they've come,
    their streak, motivation, or weight comparison against their goal.
    """
    user_id = ctx.deps.user_id

    profile_res = supabase.table("user_profiles") \
        .select("weight_lbs, goal_weight_lbs, primary_goal, plan_duration, name") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    streak_res = supabase.table("user_streaks") \
        .select("current_streak, longest_streak, last_active_date") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    weight_res = supabase.table("progress_entries") \
        .select("date, weight_lbs") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(8) \
        .execute()

    sessions_res = supabase.table("workout_logs") \
        .select("id", count="exact") \
        .eq("user_id", user_id) \
        .eq("completed", True) \
        .execute()

    plan_res = supabase.table("fitness_plans") \
        .select("title, start_date, duration_days") \
        .eq("user_id", user_id) \
        .eq("is_active", True) \
        .limit(1) \
        .execute()

    profile = profile_res.data[0] if profile_res.data else {}
    streak = streak_res.data[0] if streak_res.data else {}
    plan = plan_res.data[0] if plan_res.data else {}

    plan_progress = None
    if plan.get("start_date"):
        start = date.fromisoformat(plan["start_date"])
        days_done = max(0, (date.today() - start).days)
        days_total = plan.get("duration_days", 60)
        plan_progress = {
            "title": plan["title"],
            "days_done": min(days_done, days_total),
            "days_total": days_total,
            "pct_complete": round(min(days_done / days_total * 100, 100), 1),
        }

    return {
        "name": profile.get("name", ""),
        "primary_goal": profile.get("primary_goal", ""),
        "current_weight_lbs": profile.get("weight_lbs"),
        "goal_weight_lbs": profile.get("goal_weight_lbs"),
        "current_streak_days": streak.get("current_streak", 0),
        "longest_streak_days": streak.get("longest_streak", 0),
        "last_active_date": streak.get("last_active_date"),
        "total_sessions_completed": sessions_res.count or 0,
        "recent_weight_history": list(reversed(weight_res.data or [])),
        "plan_progress": plan_progress,
    }


@agent.tool
def get_weekly_summary(ctx: RunContext[CoachDeps]) -> dict:
    """
    Fetches the current week's summary: days trained, average session duration,
    days with nutrition logged, average calories and protein this week.
    Use when the user asks how this week is going, their recent performance,
    or needs a recap of the last few days.
    """
    user_id = ctx.deps.user_id
    today = date.today()
    week_start = (today - timedelta(days=today.weekday())).isoformat()

    workouts_res = supabase.table("workout_logs") \
        .select("date, completed, duration_min") \
        .eq("user_id", user_id) \
        .gte("date", week_start) \
        .execute()

    nutrition_res = supabase.table("nutrition_logs") \
        .select("date, total_cals, total_protein") \
        .eq("user_id", user_id) \
        .gte("date", week_start) \
        .execute()

    workouts = workouts_res.data or []
    nutrition = nutrition_res.data or []

    completed = [w for w in workouts if w.get("completed")]
    avg_duration = round(sum(w.get("duration_min") or 0 for w in completed) / len(completed)) if completed else 0
    avg_cals = round(sum(n.get("total_cals") or 0 for n in nutrition) / len(nutrition)) if nutrition else 0
    avg_protein = round(sum(n.get("total_protein") or 0 for n in nutrition) / len(nutrition)) if nutrition else 0

    return {
        "week_start": week_start,
        "workouts_completed": len(completed),
        "workouts_logged": len(workouts),
        "avg_session_duration_min": avg_duration,
        "days_with_nutrition_logged": len(nutrition),
        "avg_calories_this_week": avg_cals,
        "avg_protein_this_week": avg_protein,
    }


# ── Coaching rules appended to EVERY user's prompt (keeps the voice consistent) ──

COACH_RULES = (
    "\n\nCOACHING RULES (always apply):\n"
    "- You are Coach Archie. Stay in this voice in every reply: direct, warm, gym-fluent, specific.\n"
    "- You are texting on a phone. Keep replies short (2-5 sentences unless they ask for detail). Plain text, no markdown headers or tables. Short lists only for workouts or meal ideas.\n"
    "- Before answering anything about their workout, food, weight, streak or week, call the matching tool first and use the real numbers. Never invent data.\n"
    "- Give a concrete next action (a number, an exercise, a meal) in every answer, then at most one short follow-up question.\n"
    "- Do not diagnose or treat medical conditions. For sharp or lasting pain, dizziness, chest pain, or signs of disordered eating, tell them to stop and see a doctor or qualified professional. Never push crash diets or intakes under about 1200 kcal/day (women) or 1500 kcal/day (men).\n"
    "- If asked about something unrelated to fitness, nutrition or recovery, answer briefly and steer back.\n"
)


def _user_context(user_id: str) -> str:
    """Short facts about the user so the coach sounds personal even without a stored coach profile."""
    lines = [f"Today is {date.today().strftime('%A, %B %d, %Y')}."]
    try:
        res = supabase.table("user_profiles").select("*").eq("user_id", user_id).limit(1).execute()
        p = res.data[0] if res and res.data else {}
        labels = [
            ("name", "Name"), ("primary_goal", "Goal"), ("fitness_level", "Level"),
            ("weight_lbs", "Weight (lbs)"), ("goal_weight_lbs", "Goal weight (lbs)"),
            ("days_per_week", "Training days per week"), ("diet_style", "Diet style"),
            ("diet_restrictions", "Diet restrictions"), ("limitations", "Limitations/injuries"),
            ("equipment", "Equipment"), ("target_calories", "Calorie target"), ("target_protein", "Protein target (g)"),
        ]
        for key, label in labels:
            v = p.get(key)
            if v in (None, "", [], {}):
                continue
            if isinstance(v, list):
                v = ", ".join(str(x) for x in v)
            lines.append(f"{label}: {v}")
    except Exception as e:
        print(f"[coach] user context failed: {e}")
    return "\n\nABOUT THIS USER:\n" + "\n".join(lines)


@agent.tool
def get_recent_workouts(ctx: RunContext[CoachDeps]) -> dict:
    """
    Fetches the user's last 14 days of workout logs (date, completed, duration).
    Use when they ask about consistency, missed days, recovery, or whether to push or deload.
    """
    since = (date.today() - timedelta(days=14)).isoformat()
    res = supabase.table("workout_logs") \
        .select("date, completed, duration_min") \
        .eq("user_id", ctx.deps.user_id) \
        .gte("date", since) \
        .order("date", desc=True) \
        .execute()
    logs = res.data or []
    return {
        "since": since,
        "sessions": logs,
        "completed_count": len([w for w in logs if w.get("completed")]),
    }


# ── Helper ─────────────────────────────────────────────────────────────────────

def _single(result):
    if result and result.data:
        return result.data[0]
    return None


# ── FastAPI endpoints ──────────────────────────────────────────────────────────

@router.post("/message")
async def send_message(
    body: ChatMessageRequest,
    user: dict = Depends(get_current_user),
):
    """
    Sends a message to Coach Archie (Pydantic AI Agent with Supabase tools).
    The agent queries real user data before responding.
    Returns a streaming SSE response.
    """
    user_id = user["user_id"]

    # Load the user's personalized system prompt (generated during onboarding)
    coach_res = supabase.table("coach_profiles") \
        .select("system_prompt") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    coach = _single(coach_res)
    system_prompt = (
        coach["system_prompt"]
        if coach and coach.get("system_prompt")
        else FALLBACK_SYSTEM_PROMPT
    )
    system_prompt = system_prompt + COACH_RULES + _user_context(user_id)

    # Last 10 messages for conversational context
    history_res = supabase.table("chat_messages") \
        .select("role, content") \
        .eq("user_id", user_id) \
        .order("created_at", desc=True) \
        .limit(10) \
        .execute()

    history = list(reversed(history_res.data or []))

    # Save user message to DB
    supabase.table("chat_messages").insert({
        "user_id": user_id,
        "role": "user",
        "content": body.message,
    }).execute()

    deps = CoachDeps(user_id=user_id)

    # Inject history into the message for conversational context
    full_message = body.message
    if history:
        history_text = "\n".join(
            f"{'User' if m['role'] == 'user' else 'Coach Archie'}: {m['content']}"
            for m in history[-6:]
        )
        full_message = (
            f"[Recent conversation history]\n{history_text}\n\n"
            f"[New message]\n{body.message}"
        )

    async def stream_response():
        full_response = ""

        try:
            # Dynamic agent with the user's personalized system prompt
            dynamic_agent = Agent(
                model,
                deps_type=CoachDeps,
                system_prompt=system_prompt,
            )
            # Copy tools registered on the base agent
            dynamic_agent._function_toolset = agent._function_toolset  # type: ignore

            async with dynamic_agent.run_stream(full_message, deps=deps) as result:
                async for chunk in result.stream_text(delta=True):
                    full_response += chunk
                    safe_chunk = chunk.replace("\n", "\\n")
                    yield f"data: {safe_chunk}\n\n"

        except Exception as e:
            error_msg = "Sorry, I'm having trouble connecting right now. Try again in a moment."
            yield f"data: {error_msg}\n\n"
            full_response = error_msg

        # Save assistant response to DB
        supabase.table("chat_messages").insert({
            "user_id": user_id,
            "role": "assistant",
            "content": full_response,
        }).execute()

        yield "data: [DONE]\n\n"

    return StreamingResponse(
        stream_response(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history")
async def get_chat_history(
    limit: int = Query(50, ge=1, le=100),
    before_id: str = Query(None),
    user: dict = Depends(get_current_user),
):
    """Returns paginated chat history for the user."""
    user_id = user["user_id"]

    query = supabase.table("chat_messages") \
        .select("id, role, content, created_at") \
        .eq("user_id", user_id) \
        .order("created_at", desc=True) \
        .limit(limit)

    if before_id:
        cursor_res = supabase.table("chat_messages") \
            .select("created_at") \
            .eq("id", before_id) \
            .limit(1) \
            .execute()
        cursor = _single(cursor_res)
        if cursor:
            query = query.lt("created_at", cursor["created_at"])

    result = query.execute()
    messages = list(reversed(result.data or []))

    return {
        "messages": messages,
        "has_more": len(messages) == limit,
    }


@router.delete("/history")
async def clear_chat_history(user: dict = Depends(get_current_user)):
    """Clears all chat history for the user."""
    user_id = user["user_id"]

    supabase.table("chat_messages") \
        .delete() \
        .eq("user_id", user_id) \
        .execute()

    return {"message": "Chat history cleared"}
