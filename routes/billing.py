import logging
from datetime import datetime, timezone

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from core.config import settings
from modules.db import supabase
from modules.dependencies import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing", tags=["billing"])

stripe.api_key = settings.STRIPE_SECRET_KEY


# ── Helper: convertir StripeObject a dict plano ───────────────────────────────

def _to_dict(obj) -> dict:
    """Convierte un StripeObject o dict a dict plano."""
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, 'to_dict_recursive'):
        return obj.to_dict_recursive()
    if hasattr(obj, 'to_dict'):
        return obj.to_dict()
    try:
        return dict(obj)
    except Exception:
        return {}


# ── Helpers Supabase ──────────────────────────────────────────────────────────

def _get_or_create_stripe_customer(user_id: str, email: str) -> str:
    result = supabase.table("subscriptions") \
        .select("stripe_customer_id") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    if result.data and result.data[0].get("stripe_customer_id"):
        return result.data[0]["stripe_customer_id"]

    customer = stripe.Customer.create(
        email=email,
        metadata={"archiefit_user_id": user_id},
    )

    if result.data:
        supabase.table("subscriptions") \
            .update({"stripe_customer_id": customer.id}) \
            .eq("user_id", user_id) \
            .execute()
    else:
        supabase.table("subscriptions") \
            .insert({"user_id": user_id, "status": "free", "stripe_customer_id": customer.id}) \
            .execute()

    logger.info(f"Stripe customer creado: {customer.id} para user {user_id}")
    return customer.id


def _get_user_id_by_customer(stripe_customer_id: str):
    result = supabase.table("subscriptions") \
        .select("user_id") \
        .eq("stripe_customer_id", stripe_customer_id) \
        .limit(1) \
        .execute()
    return result.data[0]["user_id"] if result.data else None


def _update_subscription(user_id: str, status: str, stripe_sub_id=None,
                         current_period_end=None, trial_end=None):
    updates = {
        "status": status,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if stripe_sub_id:
        updates["stripe_sub_id"] = stripe_sub_id
    if current_period_end:
        updates["current_period_end"] = current_period_end.isoformat()
    if trial_end:
        updates["trial_end_at"] = trial_end.isoformat()

    existing = supabase.table("subscriptions").select("id").eq("user_id", user_id).execute()
    if existing.data:
        supabase.table("subscriptions").update(updates).eq("user_id", user_id).execute()
    else:
        supabase.table("subscriptions").insert({"user_id": user_id, **updates}).execute()

    logger.info(f"Subscription actualizada: user={user_id} status={status}")


# ── Schemas ───────────────────────────────────────────────────────────────────

class CheckoutResponse(BaseModel):
    checkout_url: str
    session_id: str


class PortalResponse(BaseModel):
    portal_url: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/create-checkout", response_model=CheckoutResponse)
async def create_checkout_session(user: dict = Depends(get_current_user)):
    user_id = user["user_id"]
    email = user.get("email", "")

    try:
        stripe_customer_id = _get_or_create_stripe_customer(user_id, email)
        app_url = settings.APP_URL or "https://app.example.com"

        session = stripe.checkout.Session.create(
            customer=stripe_customer_id,
            payment_method_types=["card"],
            mode="subscription",
            line_items=[{"price": settings.STRIPE_PRICE_ID, "quantity": 1}],
            subscription_data={
                "trial_period_days": 14,
                "metadata": {"archiefit_user_id": user_id},
            },
            success_url=f"archiefit://billing/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"archiefit://billing/cancel",
            metadata={"archiefit_user_id": user_id},
            allow_promotion_codes=True,
        )

        logger.info(f"Checkout session creada: {session.id} para user {user_id}")
        return CheckoutResponse(checkout_url=session.url, session_id=session.id)

    except stripe.StripeError as e:
        logger.error(f"Stripe error al crear checkout: {e}")
        raise HTTPException(status_code=502, detail=f"Error de pago: {e.user_message}")


@router.post("/create-portal", response_model=PortalResponse)
async def create_billing_portal(user: dict = Depends(get_current_user)):
    user_id = user["user_id"]
    email = user.get("email", "")

    try:
        stripe_customer_id = _get_or_create_stripe_customer(user_id, email)
        app_url = settings.APP_URL or "https://app.example.com"

        session = stripe.billing_portal.Session.create(
            customer=stripe_customer_id,
            return_url=f"{app_url}/settings",
        )
        return PortalResponse(portal_url=session.url)

    except stripe.StripeError as e:
        logger.error(f"Stripe portal error: {e}")
        raise HTTPException(status_code=502, detail=f"Error al abrir portal: {e.user_message}")


@router.get("/status")
async def get_billing_status(user: dict = Depends(get_current_user)):
    user_id = user["user_id"]

    result = supabase.table("subscriptions") \
        .select("status, trial_end_at, current_period_end, stripe_sub_id") \
        .eq("user_id", user_id) \
        .limit(1) \
        .execute()

    if not result.data:
        return {"status": "free", "is_pro": False, "trial_end_at": None,
                "current_period_end": None, "days_remaining": None, "stripe_sub_id": None}

    sub = result.data[0]
    status = sub.get("status", "free")
    now = datetime.now(timezone.utc)

    if status == "trial" and sub.get("trial_end_at"):
        trial_end = datetime.fromisoformat(sub["trial_end_at"].replace("Z", "+00:00"))
        if now > trial_end:
            supabase.table("subscriptions") \
                .update({"status": "expired", "updated_at": now.isoformat()}) \
                .eq("user_id", user_id) \
                .execute()
            status = "expired"

    is_pro = status in ("trial", "active")

    days_remaining = None
    end_date_str = sub.get("trial_end_at") if status == "trial" else sub.get("current_period_end")
    if end_date_str:
        try:
            end_date = datetime.fromisoformat(end_date_str.replace("Z", "+00:00"))
            days_remaining = max(0, (end_date - now).days)
        except Exception:
            pass

    return {
        "status": status,
        "is_pro": is_pro,
        "trial_end_at": sub.get("trial_end_at"),
        "current_period_end": sub.get("current_period_end"),
        "days_remaining": days_remaining,
        "stripe_sub_id": sub.get("stripe_sub_id"),
    }


@router.post("/sync-session")
async def sync_checkout_session(
    session_id: str,
    user: dict = Depends(get_current_user)
):
    """
    Called by the app right after Stripe checkout completes.
    Fetches the session from Stripe and syncs the subscription to Supabase.
    More reliable than waiting for the webhook.
    """
    user_id = user["user_id"]

    try:
        session = stripe.checkout.Session.retrieve(
            session_id,
            expand=["subscription"]
        )
        session_dict = _to_dict(session)

        # Verify session belongs to this user
        meta_user_id = (session_dict.get("metadata") or {}).get("archiefit_user_id")
        if meta_user_id != user_id:
            raise HTTPException(status_code=403, detail="Session does not belong to this user")

        if session_dict.get("status") != "complete":
            return {"synced": False, "reason": "Session not yet complete", "is_pro": False}

        subscription_id = session_dict.get("subscription")
        if not subscription_id:
            return {"synced": False, "reason": "No subscription in session", "is_pro": False}

        # subscription may already be expanded or just an id
        if isinstance(subscription_id, str):
            sub_obj = stripe.Subscription.retrieve(subscription_id)
            sub = _to_dict(sub_obj)
        else:
            sub = _to_dict(subscription_id)

        _sync_subscription(user_id, sub)
        logger.info(f"sync-session: synced subscription for user {user_id}, status={sub.get('status')}")
        return {"synced": True, "is_pro": True}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"sync-session error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except stripe.SignatureVerificationError:
        logger.warning("Webhook con firma inválida rechazado")
        raise HTTPException(status_code=400, detail="Invalid signature")

    event_type = event["type"]
    data_obj = _to_dict(event["data"]["object"])
    logger.info(f"Stripe webhook recibido: {event_type}")
    logger.info(f"Webhook data keys: {list(data_obj.keys())}")

    try:
        if event_type == "checkout.session.completed":
            _handle_checkout_completed(data_obj)
        elif event_type in ("customer.subscription.updated", "customer.subscription.created"):
            _handle_subscription_updated(data_obj)
        elif event_type == "customer.subscription.deleted":
            _handle_subscription_deleted(data_obj)
        elif event_type == "invoice.payment_succeeded":
            _handle_payment_succeeded(data_obj)
        elif event_type == "invoice.payment_failed":
            _handle_payment_failed(data_obj)
    except Exception as e:
        logger.error(f"Error procesando webhook {event_type}: {e}", exc_info=True)

    return {"received": True, "event": event_type}


# ── Webhook handlers ──────────────────────────────────────────────────────────

def _handle_checkout_completed(session: dict):
    user_id = (session.get("metadata") or {}).get("archiefit_user_id")
    if not user_id:
        customer_id = session.get("customer")
        user_id = _get_user_id_by_customer(customer_id) if customer_id else None
    if not user_id:
        logger.warning("checkout.session.completed: no se encontró user_id")
        return

    subscription_id = session.get("subscription")
    if not subscription_id:
        logger.warning("checkout.session.completed: no subscription_id")
        return

    sub_obj = stripe.Subscription.retrieve(subscription_id)
    sub = _to_dict(sub_obj)
    logger.info(f"Subscription retrieved: {sub.get('id')} status={sub.get('status')}")
    _sync_subscription(user_id, sub)


def _handle_subscription_updated(sub: dict):
    customer_id = sub.get("customer")
    user_id = _get_user_id_by_customer(customer_id)
    if not user_id:
        user_id = (sub.get("metadata") or {}).get("archiefit_user_id")
    if not user_id:
        logger.warning(f"subscription.updated: no user_id para customer {customer_id}")
        return
    _sync_subscription(user_id, sub)


def _handle_subscription_deleted(sub: dict):
    customer_id = sub.get("customer")
    user_id = _get_user_id_by_customer(customer_id)
    if not user_id:
        return
    _update_subscription(user_id=user_id, status="cancelled", stripe_sub_id=sub.get("id"))


def _handle_payment_succeeded(invoice: dict):
    customer_id = invoice.get("customer")
    user_id = _get_user_id_by_customer(customer_id)
    if not user_id:
        return
    subscription_id = invoice.get("subscription")
    if subscription_id:
        sub_obj = stripe.Subscription.retrieve(subscription_id)
        _sync_subscription(user_id, _to_dict(sub_obj))


def _handle_payment_failed(invoice: dict):
    customer_id = invoice.get("customer")
    user_id = _get_user_id_by_customer(customer_id)
    if not user_id:
        return
    _update_subscription(user_id=user_id, status="past_due",
                         stripe_sub_id=invoice.get("subscription"))


def _sync_subscription(user_id: str, sub: dict):
    status_map = {
        "trialing": "trial",
        "active": "active",
        "past_due": "past_due",
        "canceled": "cancelled",
        "unpaid": "expired",
        "incomplete": "free",
        "incomplete_expired": "expired",
        "paused": "cancelled",
    }

    stripe_status = sub.get("status", "")
    status = status_map.get(stripe_status, "free")

    current_period_end = None
    cpe = sub.get("current_period_end")
    if cpe:
        try:
            current_period_end = datetime.fromtimestamp(int(cpe), tz=timezone.utc)
        except Exception:
            pass

    trial_end = None
    te = sub.get("trial_end")
    if te:
        try:
            trial_end = datetime.fromtimestamp(int(te), tz=timezone.utc)
        except Exception:
            pass

    _update_subscription(
        user_id=user_id,
        status=status,
        stripe_sub_id=sub.get("id"),
        current_period_end=current_period_end,
        trial_end=trial_end,
    )
    logger.info(f"_sync_subscription OK: user={user_id} stripe_status={stripe_status} → status={status}")
