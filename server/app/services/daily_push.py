"""Daily roadmap guide notifications sent through the Expo Push API."""

import json
import hashlib
import logging
import os
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from google.cloud import firestore

from app.firestore import get_firestore_client


logger = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")
EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
DELIVERY_LEASE = timedelta(minutes=5)
RECEIPT_MIN_AGE = timedelta(minutes=15)


class DailyPushError(RuntimeError):
    """Raised when the scheduled push run should be retried."""


class ExpoCredentialsRejected(DailyPushError):
    """Raised when shared Expo credentials are rejected for the whole project."""


class InvalidExpoToken(RuntimeError):
    """Raised when Expo confirms that a device token is no longer registered."""


class PermanentExpoRejection(RuntimeError):
    """Raised when Expo rejects one notification without a retryable request failure."""

    def __init__(self, reason: str):
        self.reason = reason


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
) -> bool | None:
    """Persist the latest observed guide and report a change from yesterday."""
    client = get_firestore_client()
    state_ref = user_ref.collection("daily_push_state").document("current")

    @firestore.transactional
    def record(transaction: Any) -> bool | None:
        if not _push_account_is_active(client, user_ref, transaction):
            return None
        snapshot = state_ref.get(transaction=transaction)
        previous = snapshot.to_dict() or {} if snapshot.exists else {}
        if previous.get("observed_date") == today.isoformat():
            # TODO(docs): Retain yesterday's guide identity for same-day recalculation.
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

    return record(client.transaction())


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


def _claim_delivery(delivery_ref: Any, claim_id: str, today: date) -> str:
    client = get_firestore_client()

    @firestore.transactional
    def claim(transaction: Any) -> str:
        if not _push_account_is_active(client, delivery_ref.parent.parent, transaction):
            return "handled"
        now = datetime.now(timezone.utc)
        snapshot = delivery_ref.get(transaction=transaction)
        if snapshot.exists:
            current = snapshot.to_dict() or {}
            if current.get("delivery_date") == today.isoformat() and current.get("status") in {
                "sent", "skipped", "rejected"
            }:
                return "handled"
            lease_until = current.get("lease_until")
            if (
                current.get("delivery_date") == today.isoformat()
                and current.get("status") == "sending"
                and isinstance(lease_until, datetime)
                and lease_until > now
            ):
                return "leased"
        transaction.set(
            delivery_ref,
            {
                "delivery_date": today.isoformat(),
                "status": "sending",
                "claim_id": claim_id,
                "lease_until": now + DELIVERY_LEASE,
            },
        )
        return "acquired"

    return claim(client.transaction())


def _send_expo_push(token: str, guide: str) -> str:
    payload = json.dumps(
        {"to": token, "title": "오늘의 가이드", "body": guide, "channelId": "guide"}, ensure_ascii=False
    ).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    access_token = os.getenv("EXPO_ACCESS_TOKEN", "").strip()
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    request = urllib.request.Request(EXPO_PUSH_URL, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            # Shared credential failures should fail the Scheduler run, not
            # become a permanent per-recipient rejection.
            raise ExpoCredentialsRejected("Expo Push API credentials were rejected") from exc
        if exc.code == 429 or exc.code >= 500:
            raise DailyPushError("Expo Push API request failed") from exc
        raise PermanentExpoRejection(f"expo_http_{exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise DailyPushError("Expo Push API request failed") from exc
    if not isinstance(body, dict):
        raise DailyPushError("Expo Push API returned an invalid response")
    ticket = body.get("data")
    details = ticket.get("details") if isinstance(ticket, dict) else None
    error_code = details.get("error") if isinstance(details, dict) else None
    if (
        isinstance(ticket, dict)
        and ticket.get("status") == "error"
        and error_code == "DeviceNotRegistered"
    ):
        raise InvalidExpoToken
    if not isinstance(ticket, dict):
        raise DailyPushError("Expo Push API returned an invalid ticket")
    if ticket.get("status") == "error":
        if error_code == "MessageRateExceeded":
            raise DailyPushError("Expo device message rate exceeded")
        raise PermanentExpoRejection(str(error_code or "expo_ticket_rejected"))
    ticket_id = ticket.get("id")
    if ticket.get("status") != "ok" or not isinstance(ticket_id, str) or not ticket_id:
        raise DailyPushError("Expo Push API returned an invalid ticket")
    return ticket_id


def _delete_token_if_current(user_ref: Any, rejected_token: str) -> bool:
    @firestore.transactional
    def delete_if_current(transaction: Any) -> bool:
        snapshot = user_ref.get(transaction=transaction)
        if not snapshot.exists or (snapshot.to_dict() or {}).get("push_token") != rejected_token:
            return False
        transaction.update(user_ref, {"push_token": firestore.DELETE_FIELD})
        return True

    return delete_if_current(get_firestore_client().transaction())


def _finish_delivery(delivery_ref: Any, claim_id: str, values: dict[str, Any]) -> bool:
    @firestore.transactional
    def finish(transaction: Any) -> bool:
        snapshot = delivery_ref.get(transaction=transaction)
        current = snapshot.to_dict() or {} if snapshot.exists else {}
        if current.get("claim_id") != claim_id:
            return False
        transaction.update(delivery_ref, {**values, "claim_id": firestore.DELETE_FIELD, "lease_until": firestore.DELETE_FIELD})
        return True

    return finish(get_firestore_client().transaction())


def _send_receipt_request(ticket_ids: list[str]) -> dict[str, Any]:
    payload = json.dumps({"ids": ticket_ids}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    access_token = os.getenv("EXPO_ACCESS_TOKEN", "").strip()
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    request = urllib.request.Request(
        "https://exp.host/--/api/v2/push/getReceipts", data=payload, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise DailyPushError("Expo receipt request failed") from exc
    if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
        raise DailyPushError("Expo Push API returned an invalid receipt response")
    return body["data"]


def _finish_receipt(user_ref: Any, delivery_ref: Any, delivery: dict[str, Any], receipt: dict[str, Any]) -> bool:
    ticket_id = delivery.get("ticket_id")
    delivery_date = delivery.get("delivery_date")
    receipt_status = receipt.get("status")
    if receipt_status not in {"ok", "error"}:
        raise DailyPushError("Expo returned an invalid push receipt")
    details = receipt.get("details")
    error_code = details.get("error") if isinstance(details, dict) else None

    @firestore.transactional
    def update_receipt(transaction: Any) -> bool:
        snapshot = delivery_ref.get(transaction=transaction)
        current = snapshot.to_dict() or {} if snapshot.exists else {}
        if (
            current.get("delivery_date") != delivery_date
            or current.get("ticket_id") != ticket_id
            or current.get("receipt_status") != "pending"
        ):
            return False
        attempted_token = current.get("attempted_token")
        if receipt_status == "error" and error_code == "DeviceNotRegistered" and isinstance(attempted_token, str):
            user = user_ref.get(transaction=transaction).to_dict() or {}
            if user.get("push_token") == attempted_token:
                transaction.update(user_ref, {"push_token": firestore.DELETE_FIELD})
        transaction.update(
            delivery_ref,
            {
                "receipt_status": receipt_status,
                "receipt_error": error_code or firestore.DELETE_FIELD,
                "receipt_checked_at": datetime.now(timezone.utc),
            },
        )
        return True

    return update_receipt(get_firestore_client().transaction())


def _expire_receipt(client: Any, delivery_ref: Any, delivery: dict[str, Any]) -> bool:
    @firestore.transactional
    def expire(transaction: Any) -> bool:
        current = delivery_ref.get(transaction=transaction).to_dict() or {}
        if (
            current.get("receipt_status") != "pending"
            or current.get("ticket_id") != delivery.get("ticket_id")
            or current.get("sent_at") != delivery.get("sent_at")
        ):
            return False
        transaction.update(delivery_ref, {"receipt_status": "expired"})
        return True

    return expire(client.transaction())


def _delete_old_delivery(client: Any, delivery_ref: Any) -> None:
    @firestore.transactional
    def delete_if_finished(transaction: Any) -> None:
        current = delivery_ref.get(transaction=transaction).to_dict()
        if current is None or current.get("receipt_status") == "pending":
            return
        status = current.get("status")
        lease_until = current.get("lease_until")
        if status == "sending" and isinstance(lease_until, datetime) and lease_until > datetime.now(timezone.utc):
            return
        terminal = current.get("receipt_status") in {"ok", "error", "expired"} or status in {"skipped", "rejected"}
        abandoned = status in {None, "sending"} and not current.get("ticket_id")
        if terminal or abandoned:
            transaction.delete(delivery_ref)

    delete_if_finished(client.transaction())


def collect_push_receipts() -> dict[str, int]:
    """Collect Expo receipts for accepted notifications at least 15 minutes old."""
    client = get_firestore_client()
    pending: list[tuple[Any, Any, dict[str, Any]]] = []
    waiting_for_maturity = False
    expired_count = 0
    today = datetime.now(KST).date()
    for user_snapshot in client.collection("users").stream():
        user_ref = client.collection("users").document(user_snapshot.id)
        deliveries_ref = user_ref.collection("daily_push_deliveries")
        for snapshot in deliveries_ref.stream():
            delivery_ref = deliveries_ref.document(snapshot.id)
            delivery = snapshot.to_dict() or {}
            try:
                delivery_date = date.fromisoformat(str(delivery.get("delivery_date", snapshot.id)))
            except ValueError:
                delivery_date = None
            sent_at = delivery.get("sent_at")
            receipt_status = delivery.get("receipt_status")
            if receipt_status != "pending":
                lease_until = delivery.get("lease_until")
                if (
                    delivery.get("status") == "sending"
                    and isinstance(lease_until, datetime)
                    and lease_until > datetime.now(timezone.utc)
                ):
                    waiting_for_maturity = True
                if delivery_date is not None and delivery_date < today - timedelta(days=1):
                    _delete_old_delivery(client, delivery_ref)
                continue
            if not isinstance(sent_at, datetime):
                raise DailyPushError("Pending Expo receipt is missing its send timestamp")
            now = datetime.now(timezone.utc)
            if sent_at > now:
                raise DailyPushError("Pending Expo receipt has a future send timestamp")
            if sent_at <= now - timedelta(hours=24):
                expired_count += _expire_receipt(client, delivery_ref, delivery)
                continue
            if delivery.get("status") != "sent":
                continue
            if not isinstance(delivery.get("ticket_id"), str) or not isinstance(
                delivery.get("attempted_token"), str
            ):
                raise DailyPushError("Stored Expo ticket information is incomplete")
            if sent_at > now - RECEIPT_MIN_AGE:
                waiting_for_maturity = True
                continue
            pending.append((user_ref, delivery_ref, delivery))

    counts = {"checked": 0, "pending": 0, "device_not_registered": 0}
    missing_receipts = False
    for offset in range(0, len(pending), 1000):
        batch = pending[offset : offset + 1000]
        tickets = [entry[2]["ticket_id"] for entry in batch]
        receipts = _send_receipt_request(tickets)
        for user_ref, delivery_ref, delivery in batch:
            receipt = receipts.get(delivery["ticket_id"])
            if receipt is None:
                missing_receipts = True
                continue
            if not _finish_receipt(user_ref, delivery_ref, delivery, receipt):
                continue
            counts["checked"] += 1
            details = receipt.get("details") if isinstance(receipt, dict) else None
            if isinstance(details, dict) and details.get("error") == "DeviceNotRegistered":
                counts["device_not_registered"] += 1
    if expired_count:
        logger.warning("Expo push receipts expired before reconciliation: %d", expired_count)
        raise DailyPushError("Some Expo push receipts expired before reconciliation")
    if missing_receipts:
        raise DailyPushError("Expo has not returned every requested push receipt")
    if waiting_for_maturity:
        raise DailyPushError("Expo receipts are not ready yet")
    return counts


def send_daily_guides() -> dict[str, int]:
    """Send at most one eligible guide push per user per KST date."""
    client = get_firestore_client()
    now = datetime.now(timezone.utc)
    today = now.astimezone(KST).date()
    counts = {"eligible": 0, "sent": 0, "skipped": 0, "retryable": 0}
    retry_needed = False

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
        if guide_changed is None:
            counts["skipped"] += 1
            continue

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

        delivery_ref = user_ref.collection("daily_push_deliveries").document(today.isoformat())
        claim_id = uuid4().hex
        claim_status = _claim_delivery(delivery_ref, claim_id, today)
        if claim_status == "handled":
            counts["skipped"] += 1
            continue
        if claim_status == "leased":
            retry_needed = True
            counts["retryable"] += 1
            continue
        if not _is_current_push_destination(user_ref, token):
            _release_delivery(delivery_ref, claim_id)
            counts["skipped"] += 1
            continue
        try:
            ticket_id = _send_expo_push(token.strip(), guide_text)
        except InvalidExpoToken:
            if not _delete_token_if_current(user_ref, token):
                _release_delivery(delivery_ref, claim_id)
                retry_needed = True
                counts["retryable"] += 1
                continue
            if not _finish_delivery(
                delivery_ref,
                claim_id,
                {
                    "status": "skipped",
                    "reason": "device_not_registered",
                    "step": step,
                    "processed_at": datetime.now(timezone.utc),
                },
            ):
                raise DailyPushError("Daily push claim changed during token cleanup")
            counts["skipped"] += 1
            continue
        except PermanentExpoRejection as exc:
            if not _finish_delivery(
                delivery_ref,
                claim_id,
                {
                    "status": "rejected",
                    "reason": exc.reason,
                    "step": step,
                    "processed_at": datetime.now(timezone.utc),
                },
            ):
                raise DailyPushError("Daily push claim changed after provider rejection") from None
            counts["skipped"] += 1
            continue
        except ExpoCredentialsRejected:
            _release_delivery(delivery_ref, claim_id)
            raise
        except DailyPushError:
            # Finish other users now; Cloud Scheduler retries unresolved recipients.
            _release_delivery(delivery_ref, claim_id)
            retry_needed = True
            counts["retryable"] += 1
            continue
        if not _finish_delivery(
            delivery_ref,
            claim_id,
            {
                "status": "sent",
                "step": step,
                "ticket_id": ticket_id,
                "attempted_token": token,
                "receipt_status": "pending",
                "sent_at": datetime.now(timezone.utc),
            },
        ):
            logger.warning("Daily push claim changed after Expo accepted a notification")
            retry_needed = True
            counts["retryable"] += 1
            continue
        counts["sent"] += 1

    if retry_needed:
        raise DailyPushError("Some daily push recipients need another attempt")
    return counts


def _release_delivery(delivery_ref: Any, claim_id: str) -> None:
    @firestore.transactional
    def release(transaction: Any) -> None:
        snapshot = delivery_ref.get(transaction=transaction)
        current = snapshot.to_dict() or {} if snapshot.exists else {}
        if current.get("claim_id") == claim_id:
            transaction.update(
                delivery_ref,
                {"status": firestore.DELETE_FIELD, "claim_id": firestore.DELETE_FIELD,
                 "lease_until": firestore.DELETE_FIELD},
            )

    release(get_firestore_client().transaction())


def _is_current_push_destination(user_ref: Any, expected_token: str) -> bool:
    snapshot = user_ref.get()
    current = snapshot.to_dict() or {} if snapshot.exists else {}
    return (
        current.get("push_enabled") is True
        and current.get("push_token") == expected_token
        and not get_firestore_client().collection("account_deletions").document(user_ref.id).get().exists
    )


def _push_account_is_active(client: Any, user_ref: Any, transaction: Any) -> bool:
    deletion_ref = client.collection("account_deletions").document(user_ref.id)
    return not deletion_ref.get(transaction=transaction).exists and user_ref.get(transaction=transaction).exists
