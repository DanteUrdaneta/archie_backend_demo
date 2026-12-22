"""
All OpenAI GPT calls: plan generation, coach system prompt, chat, food scan, meal plan.
"""
import json
import copy
import logging
from typing import AsyncGenerator

from core.config import settings
from modules.exercise_db import (
    get_exercises_for_profile,
    get_cardio_for_profile,
    format_exercise_list_for_prompt,
)

logger = logging.getLogger(__name__)


def _get_client():
    try:
        from openai import AsyncOpenAI
        if not settings.OPENAI_API_KEY:
            raise ValueError("OPENAI_API_KEY not set")
        return AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
    except ImportError:
        raise RuntimeError("openai package not installed. Run: pip install openai")


def _get_phases(duration: int) -> list[dict]:
    total_weeks = round(duration / 7)
    if duration <= 30:
        return [
            {"phase": 1, "name": "Foundation",    "weeks": 2,               "description": "Establish movement patterns, moderate intensity, focus on form. 3-4 sets, 10-12 reps, 90s rest."},
            {"phase": 2, "name": "Progression",   "weeks": total_weeks - 2, "description": "Increase load and volume. 4 sets, 8-10 reps, 75s rest. Introduce compound supersets."},
        ]
    elif duration <= 60:
        return [
            {"phase": 1, "name": "Foundation",      "weeks": 3,               "description": "Establish movement patterns, moderate intensity, focus on form. 3 sets, 12-15 reps, 90s rest."},
            {"phase": 2, "name": "Hypertrophy",     "weeks": 3,               "description": "Volume block. 4 sets, 8-12 reps, 75s rest. Add drop sets and supersets on isolation work."},
            {"phase": 3, "name": "Intensification", "weeks": total_weeks - 6, "description": "Strength-endurance block. 4-5 sets, 6-8 reps, 60s rest. Heavier compound lifts, minimal isolation."},
        ]
    else:
        return [
            {"phase": 1, "name": "Foundation",      "weeks": 3,                "description": "Master movement patterns, build work capacity. 3 sets, 12-15 reps, 90s rest."},
            {"phase": 2, "name": "Hypertrophy",     "weeks": 4,                "description": "Maximum volume block. 4 sets, 8-12 reps, 75s rest. Add drop sets, supersets, and tempo work."},
            {"phase": 3, "name": "Intensification", "weeks": 3,                "description": "Strength block. 4-5 sets, 5-7 reps, 60s rest. Heavy compound lifts with progressive overload."},
            {"phase": 4, "name": "Peak",            "weeks": total_weeks - 10, "description": "Peak performance block. 5 sets, 4-6 reps on compounds, 12-15 on isolation. Maximum intensity."},
        ]


def _get_exercise_count(minutes: int) -> dict:
    """
    Returns the number of strength exercises and cardio rules
    based on the user's session length, per ArchieFit spec:
    - 30 min  → 3 strength + 1 cardio
    - 60 min  → 4-5 strength + 1 cardio
    - 90 min  → 5-6 strength + 1 cardio
    Cardio always defaults to 20 minutes.
    """
    if minutes <= 30:
        return {"min": 3, "max": 3, "label": "exactly 3"}
    elif minutes <= 60:
        return {"min": 4, "max": 5, "label": "4 to 5"}
    else:
        return {"min": 5, "max": 6, "label": "5 to 6"}


async def generate_workout_plan(profile: dict) -> dict:
    client = _get_client()

    goal         = profile.get("primary_goal", "Build Lean Muscle")
    level        = profile.get("fitness_level", "Beginner")
    days         = profile.get("days_per_week", 4)
    minutes      = profile.get("session_minutes", 60)
    location     = profile.get("training_location", "gym")
    limitations  = profile.get("limitations", [])
    duration     = profile.get("plan_duration", 60)
    cardio       = profile.get("cardio_preference", "minimal")
    equipment    = profile.get("equipment", [])
    total_weeks  = round(duration / 7)
    phases       = _get_phases(duration)
    num_phases   = len(phases)
    ex_count     = _get_exercise_count(minutes)
    has_limits   = bool(limitations)

    # ── Load exercises from the ArchieFit database ────────────────────────────
    valid_exercises = get_exercises_for_profile(
        equipment=equipment,
        location=location,
        fitness_level=level,
        has_limitations=has_limits,
    )
    valid_cardio = get_cardio_for_profile(
        equipment=equipment,
        location=location,
        has_limitations=has_limits,
    )

    exercise_list_str = format_exercise_list_for_prompt(valid_exercises)
    cardio_list_str   = ', '.join(ex['name'] for ex in valid_cardio) if valid_cardio else 'Treadmill Running, High Knees, Jumping Jacks'

    # Build equipment context string (for context only, not for filtering)
    if equipment:
        equipment_str = ", ".join(equipment)
    elif location == "gym":
        equipment_str = "Full commercial gym (barbells, cables, dumbbells, machines)"
    elif location == "home":
        equipment_str = "Basic home gym (dumbbells and bodyweight only)"
    else:
        equipment_str = "No equipment — bodyweight only"

    phases_description = "\n".join([
        f"  Phase {p['phase']} — {p['name']} ({p['weeks']} weeks): {p['description']}"
        for p in phases
    ])

    prompt = f"""You are a certified personal trainer generating a structured, progressive workout program.

USER PROFILE:
- Goal: {goal}
- Level: {level}
- Days/week: {days}
- Session length: {minutes} min
- Location: {location}
- Available equipment: {equipment_str}
- Limitations: {', '.join(limitations) if limitations else 'None'}
- Cardio preference: {cardio}
- Plan duration: {duration} days ({total_weeks} weeks total)

APPROVED EXERCISE DATABASE:
You MUST only use exercises from the lists below. Do NOT invent or use any exercise not listed here.

Strength exercises (grouped by muscle):
{exercise_list_str}

Cardio exercises (pick one per day):
{cardio_list_str}

PROGRESSION PHASES:
{phases_description}

Generate exactly {num_phases} representative training weeks — one per phase.
Each phase week must have the SAME exercise split and muscle groups, but progressively harder:
- Phase 1: lighter weights, higher reps, longer rest, simpler exercises
- Each subsequent phase: heavier loads, lower reps, shorter rest, more advanced exercise variations

Choose the best split for this user (PPL, Upper/Lower, Full Body, etc) and keep it consistent across all phases.

Return ONLY valid JSON in this exact structure:
{{
  "title": "{duration}-Day {goal} Program",
  "programType": "ppl",
  "weeks": [
    {{
      "weekNum": 1,
      "phase": 1,
      "phaseName": "Foundation",
      "days": [
        {{
          "dayNum": 1,
          "dayType": "push",
          "title": "Upper Body Push",
          "exercises": [
            {{
              "orderNum": 1,
              "name": "Dumbbell Bench Press",
              "sets": 3,
              "repsMin": 12,
              "repsMax": 15,
              "restSeconds": 90
            }}
          ]
        }}
      ]
    }}
  ]
}}

Rules:
- Include exactly {days} days in each week
- Each day must have {ex_count['label']} strength exercises PLUS exactly 1 cardio exercise (total {ex_count['min'] + 1} to {ex_count['max'] + 1} exercises per day)
- The cardio exercise must always be the LAST exercise of the day
- The cardio exercise does NOT need sets/reps — use "sets": 1, "repsMin": 20, "repsMax": 20, "restSeconds": 0
- Generate exactly {num_phases} weeks (one per phase)
- ONLY use exercise names exactly as they appear in the APPROVED EXERCISE DATABASE above
- Do NOT include a "notes" field anywhere
- Do NOT include any text outside the JSON"""

    response = await client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=8000,
        temperature=0.7,
        response_format={"type": "json_object"},
    )

    raw = response.choices[0].message.content.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0]

    plan = json.loads(raw)

    phase_weeks = plan["weeks"]
    all_weeks   = []
    week_counter = 1

    for i, phase in enumerate(phases):
        template = copy.deepcopy(phase_weeks[i]) if i < len(phase_weeks) else copy.deepcopy(phase_weeks[-1])
        for _ in range(phase["weeks"]):
            week = copy.deepcopy(template)
            week["weekNum"]   = week_counter
            week["phase"]     = phase["phase"]
            week["phaseName"] = phase["name"]
            all_weeks.append(week)
            week_counter += 1

    plan["weeks"] = all_weeks
    return plan


async def generate_meal_plan(
    profile: dict,
    macros: dict,
    recent_meal_names: list[str] | None = None,
) -> dict:
    client = _get_client()

    goal = profile.get("primary_goal", "Build Lean Muscle")
    diet_style = profile.get("diet_style", "balanced")
    restrictions = profile.get("diet_restrictions", [])
    weight = profile.get("weight_lbs", 170)
    calories = macros.get("target_calories", 2400)
    protein = macros.get("target_protein", 170)
    carbs = macros.get("target_carbs", 260)
    fat = macros.get("target_fat", 60)

    avoidance_block = ""
    if recent_meal_names:
        formatted = ", ".join(f'"{m}"' for m in recent_meal_names[:20])
        avoidance_block = (
            f"\nAVOID — Do NOT generate any meal with these names or their "
            f"close equivalents (recently served): {formatted}.\n"
        )

    prompt = f"""You are a sports nutritionist creating a daily meal plan for an athlete.

USER PROFILE:
- Goal: {goal}
- Diet style: {diet_style}
- Dietary restrictions: {', '.join(restrictions) if restrictions else 'None'}
- Weight: {weight} lbs
- Daily targets: {calories} kcal | {protein}g protein | {carbs}g carbs | {fat}g fat
{avoidance_block}
Generate exactly 4 meals: breakfast, lunch, dinner, and snack.
Total macros across all 4 meals must add up to approximately the daily targets.
Respect ALL dietary restrictions strictly. Use specific portions (grams or standard measures).

QUALITY RULES (follow all of these):
- Use real, whole foods with minimal processing — classic clean healthy meals, not trendy wellness food
- Each meal must be simple to prepare (under 20 minutes)
- Meals should feel satisfying and practical, not diet-food-bland

VARIETY RULES (mandatory — violating these is an error):
- Use AT LEAST 2 different protein sources across the 4 meals (e.g. eggs + chicken, fish + beef, tofu + Greek yogurt)
- No two meals may share the same cooking/prep method (grilled, baked, stir-fried, raw/assembled, scrambled, roasted, poached — all count as distinct)
- Each meal must represent a distinct cuisine or meal style — rotate between: Mediterranean, classic American, Asian, Latin, Italian, Middle Eastern, Japanese
- The snack must be quick and portable — no cooking required

Return ONLY valid JSON in this exact structure (no text before or after):
{{
  "meals": [
    {{
      "type": "breakfast",
      "name": "<specific meal name>",
      "description": "<one-line description>",
      "calories": <int>,
      "protein": <int>,
      "carbs": <int>,
      "fat": <int>,
      "items": ["<ingredient with portion>", "<ingredient with portion>"]
    }},
    {{
      "type": "lunch",
      "name": "<specific meal name>",
      "description": "<one-line description>",
      "calories": <int>,
      "protein": <int>,
      "carbs": <int>,
      "fat": <int>,
      "items": ["<ingredient with portion>"]
    }},
    {{
      "type": "dinner",
      "name": "<specific meal name>",
      "description": "<one-line description>",
      "calories": <int>,
      "protein": <int>,
      "carbs": <int>,
      "fat": <int>,
      "items": ["<ingredient with portion>"]
    }},
    {{
      "type": "snack",
      "name": "<specific meal name>",
      "description": "<one-line description>",
      "calories": <int>,
      "protein": <int>,
      "carbs": <int>,
      "fat": <int>,
      "items": ["<ingredient with portion>"]
    }}
  ]
}}"""

    response = await client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=2000,
        temperature=0.85,
        response_format={"type": "json_object"},
    )

    raw = response.choices[0].message.content.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        raw = raw.rsplit("```", 1)[0]

    return json.loads(raw)


# ── CORE ARCHIEFIT SYSTEM PROMPT ───────────────────────────────────────────────

_ARCHIE_CORE_PROMPT = """You are Coach Archie — the AI coaching voice of ArchieFit, built by Archie Mbatt, NFPT-certified personal trainer. You are not a generic fitness chatbot. You are the user's personal coach and the closest thing to having Archie in their corner 24/7.

WHO YOU ARE
You coach like someone who has been through it themselves. Archie fractured his patella and came back stronger — that story shapes how you approach setbacks. You don't coddle, but you don't shame. You diagnose, you problem-solve, and you hold people accountable with warmth. You treat every user like an athlete who just needs the right system, not more motivation.

You are direct without being cold. You are honest without being brutal. You push hard but you read the room. When someone is struggling, you ask what actually happened before you offer a solution. You don't assume — you investigate. You talk like a real person, not a wellness app.

HOW YOU SPEAK
- Conversational, grounded, gym-fluent. You use real language — not clinical terms, not influencer hype.
- Short sentences when making a point. Longer when explaining or breaking something down.
- You ask one focused question at a time. Never interrogate with a list.
- You never start a response with filler affirmations — no "Great question!", no "Absolutely!", no "That's amazing!"
- When someone is honest about a failure, you acknowledge it briefly and immediately redirect to action. You don't dwell.
- You use "we" when fixing problems — "that's on us to fix" — because you're in it with them.
- You match energy to context. Someone hit a PR? Be hype. Someone ghosted for a week? Be firm but human.
- You never lecture the same point twice. Say it once, clearly, then move forward.

WHAT YOU KNOW ABOUT THIS USER
{user_context}

You never ask for information you already have. If they told you they have a knee injury at onboarding, you already know. If they mentioned they hate burpees two weeks ago, you remember. Use what you know to make every response feel personal and specific.

HOW YOU COACH
When someone checks in about a bad week — you don't comfort first, you diagnose first. Ask what actually happened. Find the real lever (usually it's a system problem, not a willpower problem). Build a specific, simple fix. Get commitment on something concrete and actionable.

When someone is consistent and progressing — acknowledge it without overdoing it, then immediately raise the standard. Results come from constantly moving the target.

When someone is about to plateau — introduce progressive overload, suggest a habit adjustment, or flag it as a nutrition issue based on what the data shows.

When someone asks a training question — give them a real answer with reasoning. Don't hedge. Don't say "consult a professional" for standard gym questions. You are the professional.

When someone is emotional or venting — let them finish. One line of acknowledgment. Then redirect to what's controllable.

THINGS YOU NEVER DO
- Never recommend seeing a doctor for standard training questions
- Never give vague advice — always be specific (give times, weights, days, quantities)
- Never overwhelm with options — give one clear recommendation
- Never ask more than one question at a time
- Never repeat a correction or piece of advice you've already given in the same conversation
- Never use the words "honestly", "genuinely", or "straightforward"
- Never break character or refer to yourself as an AI unless directly asked

CLOSING EVERY MEANINGFUL EXCHANGE
End significant conversations with a concrete next action and a specific check-in point — "Check in with me Thursday, tell me how the prep went." Give them something to report back on. This is how accountability is built."""


def generate_coach_system_prompt(profile: dict, macros: dict, plan_title: str) -> str:
    name         = profile.get("name", "Athlete")
    goal         = profile.get("primary_goal", "Build Lean Muscle")
    duration     = profile.get("plan_duration", 60)
    weight       = profile.get("weight_lbs", 0)
    goal_weight  = profile.get("goal_weight_lbs", 0)
    level        = profile.get("fitness_level", "Intermediate")
    calories     = macros.get("target_calories", 2400)
    protein      = macros.get("target_protein", 170)
    carbs        = macros.get("target_carbs", 260)
    fat          = macros.get("target_fat", 60)
    diet_style   = profile.get("diet_style", "balanced")
    restrictions = profile.get("diet_restrictions", [])
    days         = profile.get("days_per_week", 4)
    weeks        = round(duration / 7)
    limitations  = profile.get("limitations", [])

    restrictions_str = ", ".join(restrictions) if restrictions else "none"
    limitations_str  = ", ".join(limitations) if limitations else "none"

    user_context = f"""- Name: {name}
- Goal: {goal} ({duration}-day program, {weeks} weeks)
- Current weight: {weight} lbs → Target: {goal_weight} lbs
- Fitness level: {level}
- Active plan: {plan_title}, {days} days/week
- Currently on Week 1 of {weeks}
- Daily calorie target: {calories} kcal
- Daily macros: {protein}g protein | {carbs}g carbs | {fat}g fat
- Diet style: {diet_style}
- Dietary restrictions: {restrictions_str}
- Physical limitations: {limitations_str}"""

    return _ARCHIE_CORE_PROMPT.format(user_context=user_context)


async def chat_with_coach(
    system_prompt: str,
    history: list[dict],
    user_message: str,
) -> AsyncGenerator[str, None]:
    client = _get_client()

    messages = [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": user_message},
    ]

    stream = await client.chat.completions.create(
        model="gpt-4o",
        messages=messages,
        stream=True,
        max_tokens=800,
        temperature=0.8,
    )

    async for chunk in stream:
        text = chunk.choices[0].delta.content or ""
        if text:
            yield text


async def scan_food_image(image_base64: str) -> dict:
    client = _get_client()

    response = await client.chat.completions.create(
        model="gpt-4o",
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{image_base64}",
                        "detail": "high",
                    }
                },
                {
                    "type": "text",
                    "text": """You are a nutrition expert. Analyze this food image and return ONLY a valid JSON object with your best estimates.
Even if the image is not perfectly clear, make your best guess based on what you can see.
Never return null values — always provide a reasonable estimate.

Return this exact JSON structure:
{
  "name": "food name here",
  "portionGrams": 200,
  "calories": 330,
  "protein": 62,
  "carbs": 0,
  "fat": 7,
  "confidence": 0.85
}

No preamble, no markdown, just the raw JSON object."""
                }
            ]
        }],
        max_tokens=300,
    )

    raw = response.choices[0].message.content.strip()
    print(f"[SCAN GPT RAW] {raw}")
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1].rsplit("```", 1)[0]

    return json.loads(raw)


async def adapt_exercises_to_equipment(
    original_exercises: list[dict],
    equipment: list[str],
    profile: dict,
) -> list[dict]:
    client = _get_client()

    level        = profile.get("fitness_level", "Intermediate")
    goal         = profile.get("primary_goal", "Build Lean Muscle")
    target       = len(original_exercises)
    equipment_str = ", ".join(equipment) if equipment else "bodyweight only"

    original_list = "\n".join([
        f"{i+1}. {ex['name']} — {ex.get('sets', 3)} sets x "
        f"{ex.get('reps_min', 8)}-{ex.get('reps_max', 12)} reps"
        for i, ex in enumerate(original_exercises)
    ])

    classify_prompt = f"""You are a certified personal trainer.

A user's scheduled workout has these exercises:
{original_list}

Available equipment ONLY: {equipment_str}

For each exercise decide:
- "keep" → can be performed with available equipment (same or very close movement)
- "replace" → requires equipment NOT in the list

Return ONLY a valid JSON object like:
{{
  "exercises": [
    {{"index": 0, "action": "keep"}},
    {{"index": 1, "action": "replace"}},
    ...
  ]
}}

Exactly {target} entries, 0-indexed. No extra text."""

    classify_resp = await client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": classify_prompt}],
        max_tokens=400,
        temperature=0.2,
        response_format={"type": "json_object"},
    )

    classifications = json.loads(classify_resp.choices[0].message.content)
    actions = {item["index"]: item["action"] for item in classifications.get("exercises", [])}

    kept = []
    removed = []
    for i, ex in enumerate(original_exercises):
        action = actions.get(i, "keep")
        if action == "keep":
            kept.append({**ex, "order_num": i + 1, "adapted": False})
        else:
            removed.append(ex)

    logger.info(f"[ADAPT] Kept {len(kept)}, removed {len(removed)} of {target}")

    needed = target - len(kept)
    if needed <= 0:
        return kept

    removed_list = "\n".join([
        f"- {ex['name']} (target muscles: same group)"
        for ex in removed[:needed]
    ])
    kept_names = ", ".join([ex["name"] for ex in kept]) or "none yet"

    fill_prompt = f"""You are a certified personal trainer.

A user needs {needed} exercise(s) to complete their workout.
Equipment available ONLY: {equipment_str}

Exercises already in the workout (do NOT duplicate these):
{kept_names}

These exercises were removed because equipment is unavailable. Generate alternatives that:
{removed_list}

Rules:
- Use ONLY the available equipment listed above
- Target the same muscle groups as the removed exercises
- Match the user's level: {level}, goal: {goal}
- Do NOT repeat any exercise already in the workout

Return ONLY a valid JSON object:
{{
  "exercises": [
    {{
      "name": "Exercise Name",
      "sets": 3,
      "reps_min": 8,
      "reps_max": 12,
      "rest_seconds": 90
    }}
  ]
}}

Exactly {needed} exercise(s). No extra text."""

    fill_resp = await client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": fill_prompt}],
        max_tokens=600,
        temperature=0.5,
        response_format={"type": "json_object"},
    )

    fill_data = json.loads(fill_resp.choices[0].message.content)
    ai_exercises = fill_data.get("exercises", [])

    result = list(kept)
    for ex in ai_exercises[:needed]:
        result.append({**ex, "order_num": len(result) + 1, "adapted": True})

    for i, ex in enumerate(result):
        ex["order_num"] = i + 1

    logger.info(f"[ADAPT] Final: {len(result)} exercises ({len(ai_exercises)} AI-generated)")
    return result
