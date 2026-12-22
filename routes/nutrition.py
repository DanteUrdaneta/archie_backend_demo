from fastapi import APIRouter, Depends, HTTPException, Query
from datetime import date, datetime, timezone
from modules.dependencies import get_current_user
from modules.db import supabase
from models.schema import MealEntryRequest, FoodScanRequest

router = APIRouter(prefix="/nutrition", tags=["nutrition"])


def _single(result):
    if result and result.data:
        return result.data[0]
    return None


def _get_or_create_daily_log(user_id: str, log_date: str) -> str:
    existing = supabase.table("nutrition_logs") \
        .select("id") \
        .eq("user_id", user_id) \
        .eq("date", log_date) \
        .limit(1) \
        .execute()

    log = _single(existing)
    if log:
        return log["id"]

    new_res = supabase.table("nutrition_logs").insert({
        "user_id": user_id,
        "date": log_date,
    }).execute()

    if not new_res.data:
        raise HTTPException(status_code=500, detail="Could not create nutrition log")

    return new_res.data[0]["id"]


def _recalculate_daily_totals(log_id: str):
    try:
        meals = supabase.table("meal_entries") \
            .select("calories, protein, carbs, fat") \
            .eq("log_id", log_id) \
            .execute()

        totals = {"total_cals": 0, "total_protein": 0, "total_carbs": 0, "total_fat": 0}
        for m in (meals.data or []):
            totals["total_cals"]    += m.get("calories") or 0
            totals["total_protein"] += m.get("protein")  or 0
            totals["total_carbs"]   += m.get("carbs")    or 0
            totals["total_fat"]     += m.get("fat")      or 0

        supabase.table("nutrition_logs") \
            .update({**totals, "updated_at": datetime.now(timezone.utc).isoformat()}) \
            .eq("id", log_id) \
            .execute()
    except Exception as e:
        print(f"[NUTRITION] Recalc error: {e}")


@router.post("/log")
async def log_meal(
    body: MealEntryRequest,
    user: dict = Depends(get_current_user),
):
    user_id  = user["user_id"]
    log_date = body.log_date or date.today().isoformat()
    log_id   = _get_or_create_daily_log(user_id, log_date)

    entry_res = supabase.table("meal_entries").insert({
        "log_id":        log_id,
        "meal_type":     body.meal_type,
        "name":          body.name,
        "calories":      body.calories,
        "protein":       body.protein,
        "carbs":         body.carbs,
        "fat":           body.fat,
        "portion_grams": body.portion_grams,
        "scan_method":   body.scan_method,
    }).execute()

    if not entry_res.data:
        raise HTTPException(status_code=500, detail="Error logging meal")

    _recalculate_daily_totals(log_id)
    return {"message": "Meal logged", "entry": entry_res.data[0]}


@router.get("/today")
async def get_today_nutrition(user: dict = Depends(get_current_user)):
    user_id = user["user_id"]
    today   = date.today().isoformat()

    log_res = supabase.table("nutrition_logs") \
        .select("*") \
        .eq("user_id", user_id) \
        .eq("date", today) \
        .limit(1) \
        .execute()

    log   = _single(log_res)
    meals = []
    if log:
        meals_res = supabase.table("meal_entries") \
            .select("*") \
            .eq("log_id", log["id"]) \
            .order("logged_at") \
            .execute()
        meals = meals_res.data or []

    profile_res = supabase.table("user_profiles") \
        .select("target_calories, target_protein, target_carbs, target_fat") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    profile = _single(profile_res)
    goals = {
        "calories": profile.get("target_calories") or 2000 if profile else 2000,
        "protein":  profile.get("target_protein")  or 150  if profile else 150,
        "carbs":    profile.get("target_carbs")    or 200  if profile else 200,
        "fat":      profile.get("target_fat")      or 60   if profile else 60,
    }

    totals = {
        "calories": log.get("total_cals",     0) if log else 0,
        "protein":  log.get("total_protein",  0) if log else 0,
        "carbs":    log.get("total_carbs",    0) if log else 0,
        "fat":      log.get("total_fat",      0) if log else 0,
    }

    remaining = {k: max(0, goals[k] - totals[k]) for k in goals}

    return {
        "date":      today,
        "meals":     meals,
        "totals":    totals,
        "goals":     goals,
        "remaining": remaining,
    }


@router.get("/log")
async def get_nutrition_by_date(
    log_date: str = Query(None, description="YYYY-MM-DD, defaults to today"),
    user: dict = Depends(get_current_user),
):
    user_id     = user["user_id"]
    target_date = log_date or date.today().isoformat()

    log_res = supabase.table("nutrition_logs") \
        .select("*") \
        .eq("user_id", user_id) \
        .eq("date", target_date) \
        .limit(1) \
        .execute()

    log = _single(log_res)
    if not log:
        return {"date": target_date, "meals": [], "totals": {"calories": 0, "protein": 0, "carbs": 0, "fat": 0}}

    meals_res = supabase.table("meal_entries") \
        .select("*") \
        .eq("log_id", log["id"]) \
        .order("logged_at") \
        .execute()

    return {
        "date":   target_date,
        "meals":  meals_res.data or [],
        "totals": {
            "calories": log.get("total_cals",    0),
            "protein":  log.get("total_protein", 0),
            "carbs":    log.get("total_carbs",   0),
            "fat":      log.get("total_fat",     0),
        },
    }


@router.delete("/log/{entry_id}")
async def delete_meal(entry_id: str, user: dict = Depends(get_current_user)):
    entry_res = supabase.table("meal_entries") \
        .select("log_id, nutrition_logs(user_id)") \
        .eq("id", entry_id) \
        .limit(1) \
        .execute()

    entry = _single(entry_res)
    if not entry:
        raise HTTPException(status_code=404, detail="Meal entry not found")

    supabase.table("meal_entries").delete().eq("id", entry_id).execute()
    _recalculate_daily_totals(entry["log_id"])
    return {"message": "Entry deleted"}


@router.get("/history")
async def get_nutrition_history(
    days: int = Query(30, ge=1, le=90),
    user: dict = Depends(get_current_user),
):
    user_id = user["user_id"]
    result  = supabase.table("nutrition_logs") \
        .select("date, total_cals, total_protein, total_carbs, total_fat") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(days) \
        .execute()

    return {"history": result.data or []}


@router.get("/meal-plan")
async def get_meal_plan(user: dict = Depends(get_current_user)):
    """
    Returns today's meal plan for the user.
    - If a plan was already generated today, returns the cached version (fast).
    - If no plan exists yet, generates a fresh one using the last 7 days of
      meal history to avoid repeating recent meals, then caches it.
    """
    user_id = user["user_id"]
    today = date.today().isoformat()

    # 1. Return cached plan if it exists for today
    cached_res = supabase.table("meal_plans") \
        .select("meals, macros") \
        .eq("user_id", user_id) \
        .eq("date", today) \
        .limit(1) \
        .execute()

    if cached_res.data:
        row = cached_res.data[0]
        return {
            "date": today,
            "macros": row["macros"],
            "meals": row["meals"],
            "cached": True,
        }

    # 2. Pull last 7 days of meal names to avoid repeats
    history_res = supabase.table("meal_plans") \
        .select("meals") \
        .eq("user_id", user_id) \
        .order("date", desc=True) \
        .limit(7) \
        .execute()

    recent_names: list[str] = []
    for row in (history_res.data or []):
        for meal in (row.get("meals") or []):
            name = meal.get("name")
            if name:
                recent_names.append(name)

    # 3. Get user profile + macros
    profile_res = supabase.table("user_profiles") \
        .select("*") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    profile = _single(profile_res)
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    macros = {
        "target_calories": profile.get("target_calories") or 2400,
        "target_protein":  profile.get("target_protein")  or 170,
        "target_carbs":    profile.get("target_carbs")    or 260,
        "target_fat":      profile.get("target_fat")      or 60,
    }

    # 4. Generate fresh plan with variety context
    try:
        from modules.openai_service import generate_meal_plan
        meal_plan = await generate_meal_plan(
            profile,
            macros,
            recent_meal_names=recent_names,
        )
        meals = meal_plan.get("meals", [])

        # 5. Cache today's plan
        supabase.table("meal_plans").insert({
            "user_id": user_id,
            "date":    today,
            "meals":   meals,
            "macros":  macros,
        }).execute()

        return {
            "date":   today,
            "macros": macros,
            "meals":  meals,
            "cached": False,
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Meal plan generation failed: {str(e)}",
        )


@router.post("/meal-plan/refresh")
async def refresh_meal_plan(user: dict = Depends(get_current_user)):
    """
    Forces regeneration of today's meal plan, replacing any cached version.
    Pulls the last 7 days (excluding today) as the avoidance list so the
    new plan is still varied relative to recent history.
    """
    user_id = user["user_id"]
    today = date.today().isoformat()

    # Pull last 7 days excluding today to build avoidance list
    history_res = supabase.table("meal_plans") \
        .select("meals") \
        .eq("user_id", user_id) \
        .neq("date", today) \
        .order("date", desc=True) \
        .limit(7) \
        .execute()

    recent_names: list[str] = []
    for row in (history_res.data or []):
        for meal in (row.get("meals") or []):
            name = meal.get("name")
            if name:
                recent_names.append(name)

    profile_res = supabase.table("user_profiles") \
        .select("*") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    profile = _single(profile_res)
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    macros = {
        "target_calories": profile.get("target_calories") or 2400,
        "target_protein":  profile.get("target_protein")  or 170,
        "target_carbs":    profile.get("target_carbs")    or 260,
        "target_fat":      profile.get("target_fat")      or 60,
    }

    try:
        from modules.openai_service import generate_meal_plan
        meal_plan = await generate_meal_plan(
            profile,
            macros,
            recent_meal_names=recent_names,
        )
        meals = meal_plan.get("meals", [])

        # Upsert — replace today's cached plan
        supabase.table("meal_plans").upsert(
            {
                "user_id": user_id,
                "date":    today,
                "meals":   meals,
                "macros":  macros,
            },
            on_conflict="user_id,date",
        ).execute()

        return {
            "date":   today,
            "macros": macros,
            "meals":  meals,
            "cached": False,
        }
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Meal plan refresh failed: {str(e)}",
        )

@router.post("/scan")
async def scan_food(
    body: FoodScanRequest,
    user: dict = Depends(get_current_user),
):
    try:
        from modules.openai_service import scan_food_image
        print(f"[SCAN] image_base64 length: {len(body.image_base64)}")
        result = await scan_food_image(body.image_base64)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Food scan failed: {str(e)}")


@router.get("/search")
async def search_food(
    q: str = Query(..., description="Food name to search"),
    user: dict = Depends(get_current_user),
):
    import httpx, os
    USDA_KEY = os.getenv("USDA_API_KEY", "")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(
                "https://api.nal.usda.gov/fdc/v1/foods/search",
                params={
                    "query":    q,
                    "api_key":  USDA_KEY,
                    "pageSize": 20,
                    "dataType": "Foundation,SR Legacy,Branded",
                },
            )
            data = res.json()

        def _nutrient(nutrients, nid):
            n = next((x for x in nutrients if x.get("nutrientId") == nid), None)
            v = n.get("value", 0) if n else 0
            return round(v) if v else 0

        products = [
            {
                "name":         f.get("description", "Unknown"),
                "calories":     _nutrient(f.get("foodNutrients", []), 1008),
                "protein":      _nutrient(f.get("foodNutrients", []), 1003),
                "carbs":        _nutrient(f.get("foodNutrients", []), 1005),
                "fat":          _nutrient(f.get("foodNutrients", []), 1004),
                "portionGrams": 100,
                "confidence":   1.0,
            }
            for f in (data.get("foods") or [])
            if f.get("description")
        ][:10]

        return {"results": products}

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Search failed: {str(e)}")


@router.get("/barcode/{upc}")
async def barcode_lookup(upc: str, user: dict = Depends(get_current_user)):
    import httpx, os
    USDA_KEY = os.getenv("USDA_API_KEY", "")

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(
                "https://api.nal.usda.gov/fdc/v1/foods/search",
                params={
                    "query":    upc,
                    "api_key":  USDA_KEY,
                    "pageSize": 1,
                    "dataType": "Branded",
                },
            )
            data = res.json()

        foods = data.get("foods") or []
        if foods:
            f = foods[0]
            nutrients = f.get("foodNutrients", [])

            def _n(nid):
                match = next((x for x in nutrients if x.get("nutrientId") == nid), None)
                v = match.get("value", 0) if match else 0
                return round(v) if v else 0

            return {
                "source":       "usda_fdc",
                "name":         f.get("description", "Unknown"),
                "calories":     _n(1008),
                "protein":      _n(1003),
                "carbs":        _n(1005),
                "fat":          _n(1004),
                "portionGrams": 100,
                "confidence":   1.0,
            }
        else:
            raise HTTPException(
                status_code=404,
                detail="Product not found. Try manual entry."
            )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Barcode lookup failed: {str(e)}")



@router.get("/search-raw")
async def search_food_raw(
    q: str = Query(..., min_length=1, max_length=100),
    user: dict = Depends(get_current_user),
):
    """Authenticated pass-through to USDA FoodData Central. Keeps the API key server-side."""
    import httpx, os
    key = os.getenv("USDA_API_KEY", "")
    if not key:
        raise HTTPException(status_code=503, detail="Food search is not configured")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(
                "https://api.nal.usda.gov/fdc/v1/foods/search",
                params={
                    "query": q,
                    "api_key": key,
                    "pageSize": 20,
                    "dataType": "Foundation,SR Legacy,Branded",
                },
            )
        if res.status_code != 200:
            raise HTTPException(status_code=502, detail="Food database error")
        return res.json()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Food database unavailable")
