import httpx
from fastapi import APIRouter, Depends, HTTPException
from modules.dependencies import get_current_user
from modules.db import supabase
from models.schema import RegisterRequest, LoginRequest, UpdateProfileRequest, DeviceTokenRequest
from core.config import settings

router = APIRouter(prefix="/auth", tags=["auth"])

def _single(result):
    if result and result.data:
        return result.data[0]
    return None

@router.post("/register")
async def register(body: RegisterRequest):
    """Creates a new user. Trigger auto-creates user_profiles, subscriptions, user_streaks."""
    try:
        response = supabase.auth.sign_up({
            "email": body.email,
            "password": body.password,
            "options": {"data": {"full_name": body.name or ""}},
        })
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error creating account: {str(e)}")

    if not response.user:
        raise HTTPException(status_code=400, detail="Could not create user")

    user_id = response.user.id

    try:
        supabase.table("user_profiles").upsert({
            "user_id": user_id,
            "name": body.name or "",
            "auth_provider": "email",
            "onboarding_completed": False,
        }, on_conflict="user_id").execute()

        supabase.table("subscriptions").upsert({
            "user_id": user_id,
            "status": "free",
            "plan": "free",
        }, on_conflict="user_id").execute()

        supabase.table("user_streaks").upsert({
            "user_id": user_id,
            "current_streak": 0,
            "longest_streak": 0,
        }, on_conflict="user_id").execute()

    except Exception as e:
        print(f"[WARN] Post-register profile setup failed for {user_id}: {e}")

    return {
        "message": "Account created successfully.",
        "user_id": user_id,
        "email": response.user.email,
    }

@router.post("/login")
async def login(body: LoginRequest):
    try:
        response = supabase.auth.sign_in_with_password({
            "email": body.email,
            "password": body.password,
        })
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not response.user or not response.session:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    return {
        "access_token": response.session.access_token,
        "refresh_token": response.session.refresh_token,
        "expires_in": response.session.expires_in,
        "user": {
            "user_id": response.user.id,
            "email": response.user.email,
        },
    }

@router.post("/refresh")
async def refresh_token(refresh_token: str):
    try:
        response = supabase.auth.refresh_session(refresh_token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    return {
        "access_token": response.session.access_token,
        "refresh_token": response.session.refresh_token,
        "expires_in": response.session.expires_in,
    }

@router.post("/logout")
async def logout(user: dict = Depends(get_current_user)):
    supabase.auth.sign_out()
    return {"message": "Session closed"}

@router.get("/me")
async def get_me(user: dict = Depends(get_current_user)):
    """
    Returns full user object: profile, subscription status, onboarding state, plan, streak.
    Front-end calls this on app launch to determine onboarding state.
    """
    user_id = user["user_id"]

    profile_res = supabase.table("user_profiles") \
        .select("*") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    subscription_res = supabase.table("subscriptions") \
        .select("status, plan, trial_end_at, current_period_end") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    plan_res = supabase.table("fitness_plans") \
        .select("id, title, program_type, duration_days, start_date, end_date, is_active") \
        .eq("user_id", user_id) \
        .eq("is_active", True) \
        .limit(1) \
        .execute()

    streak_res = supabase.table("user_streaks") \
        .select("current_streak, longest_streak, last_active_date") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    profile = _single(profile_res)

    # Auto-create profile for social sign-in users (Google / Apple)
    # who bypass the /register endpoint and never get a user_profiles row.
    if not profile:
        upsert_res = supabase.table("user_profiles").upsert({
            "user_id": user_id,
            "onboarding_completed": False,
            "auth_provider": "social",
        }, on_conflict="user_id").execute()
        profile = upsert_res.data[0] if upsert_res.data else None

    return {
        "user_id": user_id,
        "email": user["email"],
        "profile": profile,
        "onboarding_completed": profile.get("onboarding_completed", False) if profile else False,
        "subscription": _single(subscription_res),
        "active_plan": _single(plan_res),
        "streaks": _single(streak_res),
    }

@router.put("/me")
async def update_profile(
    body: UpdateProfileRequest,
    user: dict = Depends(get_current_user),
):
    updates = body.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="Nothing to update")

    supabase.table("user_profiles") \
        .update(updates) \
        .eq("user_id", user["user_id"]) \
        .execute()

    return {"message": "Profile updated"}

@router.post("/device-token")
async def register_device_token(
    body: DeviceTokenRequest,
    user: dict = Depends(get_current_user),
):
    """Registers a push notification token for the device."""
    supabase.table("device_tokens").upsert({
        "user_id": user["user_id"],
        "token": body.token,
        "platform": body.platform,
    }).execute()

    return {"message": "Device token registered"}

@router.delete("/me")
async def delete_account(user: dict = Depends(get_current_user)):
    user_id = user["user_id"]
    try:
        # Clean up related records first to avoid FK constraint issues
        for table in ["device_tokens", "user_streaks", "subscriptions", "fitness_plans", "user_profiles"]:
            try:
                supabase.table(table).delete().eq("user_id", user_id).execute()
            except Exception as cleanup_err:
                print(f"[WARN] Could not delete from {table}: {cleanup_err}")

        # Delete the auth user via direct REST call to bypass supabase-py auth.admin
        # header propagation issues that cause "User not allowed" errors
        async with httpx.AsyncClient() as client:
            resp = await client.delete(
                f"{settings.SUPABASE_URL}/auth/v1/admin/users/{user_id}",
                headers={
                    "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
                    "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
                },
            )
            if resp.status_code not in (200, 204):
                raise Exception(f"Supabase returned {resp.status_code}: {resp.text}")

        return {"message": "Account deleted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not delete account: {str(e)}")
