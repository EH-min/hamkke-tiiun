"""Daily roadmap guide notifications sent through the Expo Push API."""

import json
import hashlib
import os
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from google.cloud import firestore

from app.firestore import get_firestore_client


KST = ZoneInfo("Asia/Seoul")
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
DELIVERY_LEASE = timedelta(minutes=5)


class DailyPushError(RuntimeError):
    """Raised when the scheduled push run should be retried."""


class InvalidExpoToken(RuntimeError):
    """Raised when Expo confirms that a device token is no longer registered."""


def _display_step(cultivation: dict[str, Any], today: date) -> str | None:
    step = cultivation.get("current_step")
    planted_at = cultivation.get("planted_at")
    if not isinstance(step, str) or not isinstance(planted_at, str):
        return None
    if step == "plant" and today.isoformat() > planted_at:
        return "wait"
    return step


def _current_guide(cultivation: dict[str, Any], today: date) -> tuple[str, str, int] | None:
    step = _display_step(cultivation, today)
    if step is None:
        return None
    item = next(
        (
            schedule_item
            for schedule_item in cultivation.get("schedule", [])
            if isinstance(schedule_item, dict)
            and schedule_item.get("kind") == "growth"
            and schedule_item.get("step") == step
        ),
        None,
    )
    if item is None:
        return None
    guides = item.get("guides")
    if not isinstance(guides, list) or not guides:
        return None
    guide_index = cultivation.get("guide_index", 0) if step == "leaf" else 0
    if not isinstance(guide_index, int) or guide_index < 0:
        guide_index = 0
    guide = guides[guide_index] if guide_index < len(guides) else guides[0]
    if not isinstance(guide, str) or not guide.strip():
        return None
    return step, guide.strip(), guide_index


def _guide_changed_today(cultivation: dict[str, Any], step: str, today: date) -> bool:
    if step == "wait":
        try:
            return date.fromisoformat(str(cultivation.get("planted_at"))) + timedelta(days=1) == today
        except ValueError:
            return False
    step_dates = cultivation.get("step_done_at")
    return isinstance(step_dates, dict) and step_dates.get(step) == today.isoformat()


def _record_guide_state(
    user_ref: Any,
    today: date,
    cultivation_id: str,
    step: str,
    guide_index: int,
    guide_text: str,
    now: datetime,
) -> bool:
    """Persist the latest observed guide and report a change from yesterday."""
    state_ref = user_ref.collection("daily_push_state").document("current")

    @firestore.transactional
    def record(transaction: Any) -> bool:
        snapshot = state_ref.get(transaction=transaction)
        previous = snapshot.to_dict() or {} if snapshot.exists else {}
        if previous.get("observed_date") == today.isoformat():
            return previous.get("guide_changed") is True
        changed = previous.get("observed_date") == (today - timedelta(days=1)).isoformat() and (
            previous.get("cultivation_id") != cultivation_id
            or previous.get("guide_hash") != hashlib.sha256(guide_text.encode("utf-8")).hexdigest()
            or previous.get("display_step") != step
            or previous.get("guide_index") != guide_index
        )
        transaction.set(
            state_ref,
            {
                "observed_date": today.isoformat(),
                "cultivation_id": cultivation_id,
                "display_step": step,
                "guide_index": guide_index,
                "guide_hash": hashlib.sha256(guide_text.encode("utf-8")).hexdigest(),
                "guide_changed": changed,
                "observed_at": now,
            },
        )
        return changed

    return record(get_firestore_client().transaction())


def _last_record_date(user_ref: Any, cultivation_id: str) -> date | None:
    records = (
        user_ref.collection("records")
        .where("cultivation_id", "==", cultivation_id)
        .where("status", "==", "saved")
        .stream()
    )
    dates: list[date] = []
    for snapshot in records:
        raw_date = (snapshot.to_dict() or {}).get("record_date")
        if not isinstance(raw_date, str):
            continue
        try:
            dates.append(date.fromisoformat(raw_date))
        except ValueError:
            continue
    return max(dates) if dates else None


def _claim_delivery(delivery_ref: Any, claim_id: str, today: date, now: datetime) -> bool:
    @firestore.transactional
    def claim(transaction: Any) -> bool:
        snapshot = delivery_ref.get(transaction=transaction)
        if snapshot.exists:
            current = snapshot.to_dict() or {}
            if current.get("delivery_date") == today.isoformat() and current.get("status") == "sent":
                return False
            lease_until = current.get("lease_until")
            if (
                current.get("delivery_date") == today.isoformat()
                and isinstance(lease_until, datetime)
                and lease_until > now
            ):
                return False
        transaction.set(
            delivery_ref,
            {
                "delivery_date": today.isoformat(),
                "status": "sending",
                "claim_id": claim_id,
                "lease_until": now + DELIVERY_LEASE,
            },
        )
        return True

    return claim(get_firestore_client().transaction())


def _send_expo_push(token: str, guide: str) -> None:
    payload = json.dumps(
        {"to": token, "title": "오늘의 가이드", "body": guide}, ensure_ascii=False
    ).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    access_token = os.getenv("EXPO_ACCESS_TOKEN", "").strip()
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    request = urllib.request.Request(EXPO_PUSH_URL, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise DailyPushError("Expo Push API request failed") from exc
    if not isinstance(body, dict):
        raise DailyPushError("Expo Push API returned an invalid response")
    ticket = body.get("data")
    details = ticket.get("details") if isinstance(ticket, dict) else None
    if (
        isinstance(ticket, dict)
        and ticket.get("status") == "error"
        and isinstance(details, dict)
        and details.get("error") == "DeviceNotRegistered"
    ):
        raise InvalidExpoToken
    if not isinstance(ticket, dict) or ticket.get("status") != "ok":
        raise DailyPushError("Expo Push API did not accept the notification")


def send_daily_guides() -> dict[str, int]:
    """Send at most one eligible guide push per user per KST date."""
    client = get_firestore_client()
    now = datetime.now(timezone.utc)
    today = now.astimezone(KST).date()
    counts = {"eligible": 0, "sent": 0, "skipped": 0}

    for user_snapshot in client.collection("users").stream():
        user = user_snapshot.to_dict() or {}
        token = user.get("push_token")
        cultivation_id = user.get("active_cultivation_id")
        if user.get("push_enabled") is not True or not isinstance(token, str) or not token.strip():
            counts["skipped"] += 1
            continue
        if not isinstance(cultivation_id, str) or not cultivation_id:
            counts["skipped"] += 1
            continue

        user_ref = client.collection("users").document(user_snapshot.id)
        cultivation_snapshot = user_ref.collection("cultivations").document(cultivation_id).get()
        if not cultivation_snapshot.exists:
            counts["skipped"] += 1
            continue
        cultivation = cultivation_snapshot.to_dict() or {}
        if cultivation.get("status") != "active":
            counts["skipped"] += 1
            continue
        guide = _current_guide(cultivation, today)
        if guide is None:
            counts["skipped"] += 1
            continue
        step, guide_text, selected_guide_index = guide
        guide_changed = _record_guide_state(
            user_ref,
            today,
            cultivation_id,
            step,
            selected_guide_index if step == "leaf" else 0,
            guide_text,
            now,
        )

        last_record_date = _last_record_date(user_ref, cultivation_id)
        if last_record_date is None:
            try:
                last_record_date = date.fromisoformat(str(cultivation.get("planted_at")))
            except ValueError:
                counts["skipped"] += 1
                continue
        qualifies = (
            guide_changed
            or _guide_changed_today(cultivation, step, today)
            or (today - last_record_date).days >= 3
        )
        if not qualifies:
            counts["skipped"] += 1
            continue
        counts["eligible"] += 1

        delivery_ref = user_ref.collection("daily_push_delivery").document("current")
        claim_id = uuid4().hex
        if not _claim_delivery(delivery_ref, claim_id, today, now):
            counts["skipped"] += 1
            continue
        try:
            _send_expo_push(token.strip(), guide_text)
        except InvalidExpoToken:
            user_ref.update({"push_token": firestore.DELETE_FIELD})
            delivery_ref.set(
                {
                    "status": "skipped",
                    "reason": "device_not_registered",
                    "step": step,
                    "processed_at": datetime.now(timezone.utc),
                },
                merge=True,
            )
            counts["skipped"] += 1
            continue
        except DailyPushError:
            # Let a Cloud Scheduler retry reclaim the delivery after releasing this claim.
            _release_delivery(delivery_ref, claim_id)
            raise
        delivery_ref.set(
            {"status": "sent", "step": step, "sent_at": datetime.now(timezone.utc)},
            merge=True,
        )
        counts["sent"] += 1

    return counts


def _release_delivery(delivery_ref: Any, claim_id: str) -> None:
    @firestore.transactional
    def release(transaction: Any) -> None:
        snapshot = delivery_ref.get(transaction=transaction)
        current = snapshot.to_dict() or {} if snapshot.exists else {}
        if current.get("claim_id") == claim_id:
            transaction.delete(delivery_ref)

    release(get_firestore_client().transaction())
