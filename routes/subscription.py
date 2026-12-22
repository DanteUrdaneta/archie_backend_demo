from fastapi import APIRouter, Depends, HTTPException
from datetime import datetime, timezone
from modules.dependencies import get_current_user
from modules.db import supabase

router = APIRouter(prefix="/subscription", tags=["subscription"])


def _single(result):
    if result and result.data:
        return result.data[0]
    return None


@router.get("/status")
async def get_subscription_status(user: dict = Depends(get_current_user)):
    """
    Returns the user's current subscription status.
    Status values: 'free' | 'trial' | 'active' | 'cancelled' | 'expired'
    """
    user_id = user["user_id"]

    result = supabase.table("subscriptions") \
        .select("status, plan, trial_start_at, trial_end_at, current_period_end, revenue_cat_id") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    sub = _single(result)
    if not sub:
        return {
            "status": "free",
            "plan": None,
            "is_pro": False,
            "trial_end_at": None,
            "current_period_end": None,
        }

    status = sub.get("status", "free")

    # Check if trial expired
    if status == "trial" and sub.get("trial_end_at"):
        trial_end = datetime.fromisoformat(sub["trial_end_at"].replace("Z", "+00:00"))
        if datetime.now(timezone.utc) > trial_end:
            # Auto-expire trial
            supabase.table("subscriptions") \
                .update({"status": "expired", "updated_at": datetime.now(timezone.utc).isoformat()}) \
                .eq("user_id", user_id) \
                .execute()
            status = "expired"

    is_pro = status in ("trial", "active")

    return {
        "status": status,
        "plan": sub.get("plan"),
        "is_pro": is_pro,
        "trial_end_at": sub.get("trial_end_at"),
        "current_period_end": sub.get("current_period_end"),
    }

