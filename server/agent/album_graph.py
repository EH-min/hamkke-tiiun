import json
import logging
import re
from collections import Counter
from datetime import date
from typing import Annotated, Any, Literal, TypedDict, get_args

from google.cloud import firestore
from google.genai import types
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field, StringConstraints

from app.firestore import get_firestore_client
from app.models import Activity, ChangeKind
from app.services.account_deletion import account_deletion_pending
from app.services.gemini import get_album_gemini_model, get_gemini_client
from agent.graph import PAST_LOOK_UNSAFE, past_look
from agent.privacy import mask_child_name

logger = logging.getLogger(__name__)


class AlbumValidationError(ValueError):
    """앨범 문장 검증 실패. code는 어떤 규칙에 걸렸는지만 알려 주는 고정 값이라 로그에 남겨도 입력(이름·일기·사진)이 섞이지 않는다."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class AlbumSentence(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    evidence_ids: list[str] = Field(min_length=1, max_length=4)


class ChapterText(BaseModel):
    step: Literal["plant", "wait", "sprout", "leaf", "harvest", "extra"]
    child_sentences: list[AlbumSentence] = Field(min_length=1, max_length=3)
    plant_sentences: list[AlbumSentence] = Field(min_length=1, max_length=3)
    child_closing: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=90)]
    plant_closing: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=90)]


class AlbumText(BaseModel):
    chapters: list[ChapterText] = Field(max_length=6)


class AlbumState(TypedDict, total=False):
    uid: str
    cultivation_id: str
    build_id: str
    harvested_at: str
    harvest_confirmed_at: Any
    user: dict[str, Any]
    active: bool
    records: list[dict[str, Any]]
    grouped_records: dict[str, list[dict[str, Any]]]
    chapters: list[dict[str, Any]]
    album: dict[str, Any]


STEP_ORDER = {"plant": 0, "wait": 1, "sprout": 2, "leaf": 3, "harvest": 4, "extra": 5}
DRAWING_COMPARISON = (
    r"그림(?:(?:을|과|이랑|하고)\s*(?:(?!그렸|그려|그리고|그리[고며]|사진을|[,.!?;])[^\n]){0,28}?|\s*)비교"
)
HARVESTED_COOKING = (
    r"(?:수확한|거둔)\s*(?:재료|상추|채소|잎|작물)\s*"
    r"(?:으?로|[을를]\s*(?:넣어|사용해|활용해))\s*(?:(?:함께|같이|직접)\s*)?"
    r"(?:(?:요리(?:를)?\s*(?:했|해\s*(?:봤|보았)))|(?:(?:샌드위치|샐러드)(?:를)?\s*만들었))"
)
DIARY_ACTIVITY_PATTERNS = {
    "drawing": re.compile(r"그림(?:을)?\s*(?:같이\s*|함께\s*|직접\s*)?(?:그렸|그려\s*(?:봤|보았|줬)|그리고\s*(?:나서|사진))"),
    "drawing_comparison": re.compile(DRAWING_COMPARISON + r"(?:했|해\s*(?:봤|보았))"),
    "photo_comparison": re.compile(r"사진.{0,35}비교(?:했|해\s*(?:봤|보았))"),
    "sandwich_making": re.compile(r"샌드위치(?:를)?\s*(?:같이\s*|함께\s*|직접\s*)?(?:만들었|만들어\s*먹었)"),
    "salad_making": re.compile(r"샐러드(?:를)?\s*(?:같이\s*|함께\s*|직접\s*)?(?:만들었|만들어\s*먹었)"),
    "harvest_cooking": re.compile(HARVESTED_COOKING),
}
UNCONFIRMED_DIARY_ACTIVITY = re.compile(
    r"않|못|안\s+|싶|계획|예정|보자|볼까|하려|그리려|만들려|아쉽|만약|라면|으면|것\s*같|생각|(?:건|것은|뜻은|말은)\s*아니|[?？]"
)


def _album_ref(uid: str, cultivation_id: str):
    return (
        get_firestore_client()
        .collection("users")
        .document(uid)
        .collection("albums")
        .document(cultivation_id)
    )


def _write_if_building(state: AlbumState, values: dict[str, Any]) -> bool:
    album_ref = _album_ref(state["uid"], state["cultivation_id"])

    @firestore.transactional
    def write(transaction: Any) -> bool:
        snapshot = album_ref.get(transaction=transaction)
        album = snapshot.to_dict() or {}
        if (
            not snapshot.exists
            or album.get("status") != "building"
            or album.get("build_id") != state["build_id"]
        ):
            return False
        transaction.update(album_ref, values)
        return True

    return write(get_firestore_client().transaction())


def load_context(state: AlbumState) -> dict[str, Any]:
    if account_deletion_pending(state["uid"]):
        return {"active": False}
    user_ref = get_firestore_client().collection("users").document(state["uid"])
    cultivation_ref = user_ref.collection("cultivations").document(state["cultivation_id"])
    album_ref = user_ref.collection("albums").document(state["cultivation_id"])
    cultivation_snapshot = cultivation_ref.get()
    album_snapshot = album_ref.get()
    user_snapshot = user_ref.get()
    if not cultivation_snapshot.exists or not album_snapshot.exists:
        return {"active": False}
    album = album_snapshot.to_dict() or {}
    if album.get("status") != "building" or album.get("build_id") != state["build_id"]:
        return {"active": False}
    cultivation = cultivation_snapshot.to_dict() or {}
    if cultivation.get("status") != "done":
        return {"active": False}

    records = [
        {"record_id": snapshot.id, **(snapshot.to_dict() or {})}
        for snapshot in user_ref.collection("records")
        .where("cultivation_id", "==", state["cultivation_id"])
        .where("status", "==", "saved")
        .stream()
        if (snapshot.to_dict() or {}).get("delete_pending") is not True
    ]
    records.sort(key=lambda item: (str(item.get("record_date", "")), str(item.get("created_at", ""))))
    if not records:
        _write_if_building(
            state,
            {
                "status": "failed",
                "dispatch_status": firestore.DELETE_FIELD,
                "dispatch_lease_until": firestore.DELETE_FIELD,
            },
        )
        return {"active": False}

    return {
        "active": True,
        "records": records,
        "harvested_at": str(cultivation.get("harvested_at") or ""),
        "harvest_confirmed_at": album.get("created_at"),
        # 식물 모습 한 줄에 등록된 이름·호칭이 섞였는지 거르는 데만 쓴다. Gemini에는 보내지 않는다.
        "user": {key: (user_snapshot.to_dict() or {}).get(key, "") for key in ("child_name", "call_name")},
    }


def collect_records(state: AlbumState) -> dict[str, Any]:
    records = state["records"]
    confirmed_at = state.get("harvest_confirmed_at")
    harvest_date = state.get("harvested_at") or None
    if not harvest_date:  # 예전 데이터 대비: 수확일이 없으면 AI가 처음 수확으로 본 날
        harvest_dates = [
            str(record.get("record_date", ""))
            for record in records
            if record.get("kind", "roadmap") == "roadmap" and record.get("step") == "harvest"
        ]
        harvest_date = min(harvest_dates) if harvest_dates else None

    def is_extra(record: dict[str, Any]) -> bool:
        record_date = str(record.get("record_date", ""))
        saved_at = record.get("saved_at")
        if harvest_date and record_date > harvest_date:
            return True
        return bool(confirmed_at and saved_at and saved_at > confirmed_at)

    extra = [record for record in records if is_extra(record)]
    main = [record for record in records if not is_extra(record)]
    # 단계 매칭은 본편 기록만 기준으로 쓴다.
    roadmap = [
        record for record in main
        if record.get("kind", "roadmap") == "roadmap" and record.get("step") in STEP_ORDER
    ]

    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in main:
        step = record.get("step")
        if record.get("kind", "roadmap") == "free" or step not in STEP_ORDER:
            record_date = str(record.get("record_date", ""))
            prior = [item for item in roadmap if str(item.get("record_date", "")) <= record_date]
            step = max(
                prior,
                key=lambda item: (
                    str(item.get("record_date", "")),
                    STEP_ORDER.get(str(item.get("step", "")), -1),
                ),
                default={"step": "plant"},
            ).get("step", "plant")
        grouped.setdefault(str(step), []).append(record)
    if extra:
        grouped["extra"] = extra

    if not grouped:
        _write_if_building(
            state,
            {
                "status": "failed",
                "dispatch_status": firestore.DELETE_FIELD,
                "dispatch_lease_until": firestore.DELETE_FIELD,
            },
        )
        return {"grouped_records": {}, "active": False}
    return {"grouped_records": grouped, "active": True}


def _safe_plant_line(text: Any, user: dict[str, Any]) -> str | None:
    """식물 모습 한 줄을 앨범 근거로 쓸 수 있으면 다듬어 돌려준다. 일기 '재배 기억'과 같은 기준:
    사람·이름 자리표시·경로가 나오거나 등록된 이름·호칭이 들어 있으면 쓰지 않는다(05-agent.md, 09-privacy.md)."""
    if not isinstance(text, str):
        return None
    text = " ".join(text.split())
    if not text or len(text) > 120 or PAST_LOOK_UNSAFE.search(text):
        return None
    if mask_child_name(text, user.get("call_name", ""), user.get("child_name", "")) != text:
        return None
    return text


def _plant_notes(record: dict[str, Any], user: dict[str, Any]) -> dict[str, str]:
    """성장 기록의 식물 모습(단계를 믿은 기록의 AI 판단 한 줄)과 지난 기록과의 변화 한 줄만 돌려준다.
    일기 본문과 사진 설명 원문은 보내지 않는다."""
    if record.get("kind", "roadmap") != "roadmap":
        return {}
    change = record.get("change")
    notes = {
        "plant_look": _safe_plant_line(past_look(record), user),
        "plant_change": _safe_plant_line(change.get("text") if isinstance(change, dict) else None, user),
    }
    return {key: value for key, value in notes.items() if value}


def _diary_activities(final_text: Any) -> list[str]:
    """Extract allowlisted activity codes locally; never preserve matched text."""
    if not isinstance(final_text, str):
        return []
    detected: dict[str, None] = {}
    for sentence in re.split(r"(?<=[.!?。！？])|\n+", final_text):
        if UNCONFIRMED_DIARY_ACTIVITY.search(sentence):
            continue
        for activity, pattern in DIARY_ACTIVITY_PATTERNS.items():
            if pattern.search(sentence):
                detected.setdefault(activity, None)
    return list(detected)


HARVESTED_INGREDIENT_CLAIM = re.compile(
    r"(?:수확한|거둔)\s*(?:재료|상추|채소|잎|작물)\s*(?:으?로|[을를]\s*(?:넣|사용|활용|쓰|썼|쓴)|[이가]\s*들어(?:간|갔|가|있))"
    r"|(?:수확물|결실).{0,12}(?:식탁|맛보)"
)
ALBUM_EVENT_MENTIONS = {
    "plant": re.compile(r"씨앗.{0,12}(?:심었|심은|심기)"),
    "water_nutrient": re.compile(r"영양제|물을\s*(?:주|챙|보충)"),
    "thinning": re.compile(r"솎아"),
    "observe": re.compile(r"관찰했|관찰한"),
    "harvest_taste": re.compile(
        r"수확(?:을|를)?\s*(?:했|하였|하고|하며|하던|하는|마쳤|마치고|끝냈|진행했|진행하고|한\s*(?:기록|날|뒤|후))"
        r"|거두(?:었|어|고|며|는)|거뒀|거둬(?:들였|서|요|봤)?"
    ),
    "drawing": re.compile(r"그림.{0,15}(?:그렸|그린|그려)"),
    "drawing_comparison": re.compile(DRAWING_COMPARISON),
    "photo_comparison": re.compile(r"사진.{0,20}비교"),
    "sandwich_making": re.compile(r"샌드위치"),
    "salad_making": re.compile(r"샐러드"),
    "harvest_cooking": re.compile(HARVESTED_COOKING + "|" + HARVESTED_INGREDIENT_CLAIM.pattern),
    "sprouted": re.compile(r"싹.{0,10}(?:돋|나왔|튼)"),
    "more_leaves": re.compile(r"잎.{0,10}늘"),
    "flowered": re.compile(r"꽃.{0,10}(?:피었|폈|핀)"),
    "grew": re.compile(r"(?:키|크기)가\s*(?:커|컸)"),
    "similar": re.compile(r"뚜렷한\s*변화가\s*없"),
}
KOREAN_ALBUM_DATE = r"(?:(\d{4})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일"
EXPLICIT_ALBUM_DATE = re.compile(rf"(?<!\d)(?:\d{{4}}-\d{{2}}-\d{{2}}|{KOREAN_ALBUM_DATE})(?!\d)")
CLOSING_ACTIVITY_CLAIM = re.compile(
    r"(?:물|영양제)(?:을|를)?.{0,16}(?:주었|줬|보충했|챙겼)|"
    r"(?:샌드위치|샐러드|요리).{0,20}(?:만들|했|먹었)|맛봤|맛보았|먹었"
)
SAME_OCCASION = re.compile(
    r"같은\s*날|그\s*날|이날|동시에|직후|(?:수확한|관찰한|그린|심은|본|마친|그리고\s*난)\s*날|하면서|하는\s*동안"
)
SAME_DAY_REFERENCE = re.compile(r"그\s*날|이날")
COOKING_CODES = {"sandwich_making", "salad_making", "harvest_cooking"}
TASTING_MENTION = re.compile(r"맛봤|맛보았|맛보고|먹었|먹어\s*보")


def _event_dates(observations: list[dict[str, Any]]) -> dict[str, set[str]]:
    by_code: dict[str, set[str]] = {}
    for entry in observations:
        for code in [
            *entry.get("activities", []),
            entry.get("change_kind"),
        ]:
            if code in ALBUM_EVENT_MENTIONS:
                by_code.setdefault(code, set()).add(entry["record_date"])
        # A diary can describe an earlier day. Keep the activity as evidence
        # without treating the date of the containing record as its event date.
        for code in entry.get("diary_activities", []):
            if code in ALBUM_EVENT_MENTIONS:
                by_code.setdefault(code, set())
    observation_dates = set().union(*(by_code.get(change, set()) for change in get_args(ChangeKind)))
    if observation_dates:
        by_code.setdefault("observe", set()).update(observation_dates)
    return by_code


def _date_matches(label: str, recorded: str) -> bool:
    try:
        day = date.fromisoformat(recorded)
    except ValueError:
        return False
    korean = re.fullmatch(KOREAN_ALBUM_DATE, label)
    if not korean:
        return label == recorded
    year, month, day_number = korean.groups()
    return (
        (year is None or int(year) == day.year)
        and int(month) == day.month
        and int(day_number) == day.day
    )


def _date_groups(sentence: str, labels: list[re.Match[str]]) -> list[list[re.Match[str]]]:
    groups: list[list[re.Match[str]]] = []
    for label in labels:
        if groups and re.fullmatch(r"\s*(?:과|와|및|,)\s*", sentence[groups[-1][-1].end():label.start()]):
            groups[-1].append(label)
        else:
            groups.append([label])
    return groups


def _activity_date_group(
    sentence: str, mention: re.Match[str], groups: list[list[re.Match[str]]]
) -> list[re.Match[str]]:
    overlapping = [
        group for group in groups
        if group[0].start() < mention.end() and group[-1].end() > mention.start()
    ]
    if overlapping:
        if len(overlapping) > 1:
            raise AlbumValidationError("DATE_NOT_ATTRIBUTED", "Album caption did not clearly attribute a date to an activity.")
        return overlapping[0]

    before = [group for group in groups if group[-1].end() <= mention.start()]
    after = [group for group in groups if group[0].start() >= mention.end()]
    if not before:
        return after[0]
    if not after:
        return before[-1]

    left, right = before[-1], after[0]
    left_gap = sentence[left[-1].end():mention.start()]
    right_gap = sentence[mention.end():right[0].start()]
    # An activity can modify the date that follows it ("물을 주었던 6월 1일").
    postfix = re.fullmatch(
        r"\s*(?:[^,;.!?]{0,12}?(?:었던|았던|였던|했던|하던|던|준)(?:\s+날)?|"
        r"[^,;.!?]{0,16}?(?:날짜|날|때)(?:은|는|이|가)?)\s*",
        right_gap,
    )
    if postfix and not any(pattern.search(right_gap) for pattern in ALBUM_EVENT_MENTIONS.values()):
        return right
    if re.match(r"\s*(?:이고|이었고|이며|이었으며)", left_gap):
        return right
    if re.match(r"\s*(?:에는|에도|엔|에|부터)", left_gap):
        return left
    if re.fullmatch(r"\s*(?:(?:었|았|였|했|하)?(?:고|으며|면서)|준 뒤)\s*[,;]?\s*", right_gap):
        return left
    raise AlbumValidationError("DATE_NOT_ATTRIBUTED", "Album caption did not clearly attribute a date to an activity.")


def _validate_explicit_dates(
    sentence: str, labels: list[re.Match[str]], event_dates: dict[str, set[str]], cited_days: set[str]
) -> list[set[str]]:
    possible_dates = list(event_dates.values())
    if not labels:
        return possible_dates
    if not event_dates:
        if any(not any(_date_matches(label[0], day) for day in cited_days) for label in labels):
            raise AlbumValidationError("DATE_UNRELATED_RECORD", "Album caption attributed a date to an unrelated cited record.")
        return []

    groups = _date_groups(sentence, labels)
    attributed_dates = []
    assigned_positions = set()
    for code, days in event_dates.items():
        for mention in ALBUM_EVENT_MENTIONS[code].finditer(sentence):
            group = _activity_date_group(sentence, mention, groups)
            matching_days: set[str] = set()
            for label in group:
                compatible = {day for day in days if _date_matches(label[0], day)}
                if not compatible:
                    raise AlbumValidationError("DATE_UNRECORDED", "Album caption attributed an activity to an unrecorded date.")
                matching_days.update(compatible)
                assigned_positions.add(label.start())
            attributed_dates.append(matching_days)
    if len(assigned_positions) != len(labels):
        raise AlbumValidationError("DATE_EACH_NOT_ATTRIBUTED", "Album caption did not clearly attribute each date to an activity.")
    return attributed_dates


def _render_album_closing(closing: str) -> str:
    closing_mentions_activity = any(
        pattern.search(closing)
        for code, pattern in ALBUM_EVENT_MENTIONS.items()
        if code not in {"water_nutrient", *COOKING_CODES}
    )
    if (
        EXPLICIT_ALBUM_DATE.search(closing)
        or CLOSING_ACTIVITY_CLAIM.search(closing)
        or HARVESTED_INGREDIENT_CLAIM.search(closing)
        or closing_mentions_activity
    ):
        raise AlbumValidationError("CLOSING_NOT_REFLECTIVE", "Keep the album closing reflective, without stating activities or dates.")

    if TASTING_MENTION.search(closing):
        raise AlbumValidationError("TASTING_INFERRED", "Album caption inferred tasting from a harvest or cooking record.")
    return " ".join(closing.split())


def _validate_caption_dates(
    sentences: list[tuple[str, dict[str, set[str]], set[str]]],
    closing: str,
    chapter_dates: dict[str, set[str]],
) -> None:
    if closing:
        _render_album_closing(closing)
    if TASTING_MENTION.search(" ".join(text for text, _, _ in sentences)):
        raise AlbumValidationError("TASTING_INFERRED", "Album caption inferred tasting from a harvest or cooking record.")

    previous_dates: set[str] | None = None
    for text, cited, cited_days in sentences:
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
            if HARVESTED_INGREDIENT_CLAIM.search(sentence) and "harvest_cooking" not in cited:
                raise AlbumValidationError("HARVEST_NO_EVIDENCE", "Album sentence cited no evidence for a harvested ingredient.")
            mentioned = {
                code: dates & chapter_dates.get(code, dates)
                for code, dates in cited.items()
                if ALBUM_EVENT_MENTIONS[code].search(sentence)
            }
            labels = list(EXPLICIT_ALBUM_DATE.finditer(sentence))
            attributed = _validate_explicit_dates(sentence, labels, mentioned, cited_days)
            matched_days = {day for day in cited_days if any(_date_matches(label[0], day) for label in labels)}
            related = set.intersection(*attributed) if attributed else matched_days if labels else cited_days
            if reference := SAME_DAY_REFERENCE.search(sentence):
                # "그날" 앞에 같은 문장의 날짜가 있으면 그 날짜가 기준이다(예: "6월 2일에 관찰했고, 그날 …").
                # 없을 때만 앞 문장의 날짜를 쓴다.
                labels_before_reference = [label for label in labels if label.end() <= reference.start()]
                if labels_before_reference:
                    anchor_dates = {
                        day for day in matched_days
                        if any(_date_matches(label[0], day) for label in labels_before_reference)
                    }
                    if len(anchor_dates) != 1:
                        raise AlbumValidationError("SAME_DAY_AMBIGUOUS", "Album caption used an ambiguous same-day reference.")
                    related &= anchor_dates
                elif previous_dates:
                    related &= previous_dates
                elif not labels:
                    related = set()
                if not related:
                    raise AlbumValidationError("SAME_DAY_NO_SHARED_DATE", "Album caption used a same-day reference without a shared cited date.")
                previous_dates = related
            elif SAME_OCCASION.search(sentence) and len(attributed) > 1 and not related:
                raise AlbumValidationError("DIFFERENT_DATES_COMBINED", "Album caption combined activities recorded on different dates.")
            elif any(not days for days in attributed):
                previous_dates = set()
            else:
                previous_dates = related or (set.union(*attributed) if attributed else matched_days if labels else cited_days)


def _render_album_body(
    sentences: list[AlbumSentence],
    evidence: dict[str, dict[str, Any]],
    chapter_dates: dict[str, set[str]],
) -> str:
    cited_sentences = []
    for sentence in sentences:
        if len(set(sentence.evidence_ids)) != len(sentence.evidence_ids) or any(
            evidence_id not in evidence for evidence_id in sentence.evidence_ids
        ):
            raise AlbumValidationError("INVALID_EVIDENCE_ID", "Album sentence cited invalid evidence.")
        observations = [
            evidence[evidence_id] for evidence_id in sentence.evidence_ids
            if "record_date" in evidence[evidence_id]
        ]
        cited = _event_dates(observations)
        for code, pattern in ALBUM_EVENT_MENTIONS.items():
            if pattern.search(sentence.text) and code not in cited:
                raise AlbumValidationError(
                    "ACTIVITY_NOT_IN_EVIDENCE",
                    f"The cited records do not support {code}. If a supporting observation exists, cite it. "
                    "Otherwise remove the claim. The step label is not evidence.",
                )
        cited_sentences.append((sentence.text, cited, {item["record_date"] for item in observations}))

    body = " ".join(sentence.text for sentence in sentences)
    if len(body) > 400:
        raise AlbumValidationError("BODY_TOO_LONG", "Album chapter body exceeds its length limit.")
    _validate_caption_dates(cited_sentences, "", chapter_dates)
    return body



# 두 번째 응답에서도 문구 검증에 실패한 필드만 이 서버 기본 문구로 채운다. 기록을 돌아본다는 말뿐이라 발아·수확·시식·날짜를 말하지 않고,
# 쓰기 전에 모델 응답과 같은 검증을 거친다. 본문에는 챕터의 overview 근거를 붙인다.
FALLBACK_BODY = {"child": "함께 남긴 기록을 다시 살펴봐요.", "plant": "식물과 함께한 시간을 돌아봐요."}
FALLBACK_CLOSING = {"child": "이 장은 오래 펼쳐 두고 싶어요.", "plant": "이 페이지에는 한참 더 머물고 싶어요."}


def _fallback_part(
    step: str,
    field: str,
    evidence: dict[str, dict[str, Any]],
    dates_by_code: dict[str, set[str]],
    original: AlbumValidationError,
) -> str:
    view = field.split("_", 1)[0]
    try:
        if field.endswith("_sentences"):
            sentence = AlbumSentence(text=FALLBACK_BODY[view], evidence_ids=[f"{step}-overview"])
            text = _render_album_body([sentence], evidence, dates_by_code)
        else:
            text = _render_album_closing(FALLBACK_CLOSING[view])
    except AlbumValidationError:
        raise original
    # 교체했다는 사실과 원래 걸린 규칙만 고정 코드로 남긴다(문장은 남기지 않는다).
    logger.warning("Album caption fallback used (%s/%s): FALLBACK_USED, original=%s", step, field, original.code)
    return text


def write_chapters(state: AlbumState) -> dict[str, Any]:
    grouped = state["grouped_records"]
    context = []
    dates_by_step = {}
    evidence_by_step = {}
    for step in sorted(grouped, key=STEP_ORDER.__getitem__):
        subjects: Counter[str] = Counter()
        emotions: Counter[str] = Counter()
        closeup_count = 0
        photo_count = 0
        dates = []
        observations = []
        for record in grouped[step]:
            record_date = str(record.get("record_date", ""))
            dates.append(record_date)
            activities = list(dict.fromkeys(
                activity for activity in (record.get("activities") or []) if activity in get_args(Activity)
            ))
            change = record.get("change") or {}
            change_kind = change.get("kind")
            observation: dict[str, Any] = {"record_date": record_date}
            if activities:
                observation["activities"] = activities
            if change_kind in get_args(ChangeKind):
                observation["change_kind"] = change_kind
            observation.update(_plant_notes(record, state.get("user") or {}))
            diary_activities = _diary_activities(record.get("final_text"))
            if diary_activities:
                observation["diary_activities"] = diary_activities
            if len(observation) > 1:
                observations.append(observation)
            for photo in record.get("photos", []):
                if photo.get("usable") is False:
                    continue
                photo_count += 1
                subjects[str(photo.get("subject") or "unknown")] += 1
                emotions[str(photo.get("child_emotion") or "unknown")] += 1
                closeup_count += int(photo.get("plant_closeup") is True)
        preferred = sorted(
            observations, key=lambda entry: ("diary_activities" not in entry, "plant_look" not in entry and "plant_change" not in entry)
        )[:12]
        selected = sorted(preferred, key=lambda entry: entry["record_date"])
        evidence = {f"{step}-{index}": entry for index, entry in enumerate(selected, start=1)}
        overview_id = f"{step}-overview"
        evidence_by_step[step] = {overview_id: {}, **evidence}
        dates_by_code = _event_dates(selected)
        dates_by_step[step] = dates_by_code
        context.append({
            "step": step,
            "overview_evidence_id": overview_id,
            "recorded_event_dates": {code: sorted(days) for code, days in dates_by_code.items()},
            "record_count": len(grouped[step]),
            "first_date": min(dates),
            "last_date": max(dates),
            "photo_count": photo_count,
            "subjects": dict(subjects),
            "child_emotions": dict(emotions),
            "plant_closeup_count": closeup_count,
            "recorded_observations": [{"evidence_id": evidence_id, **entry} for evidence_id, entry in evidence.items()],
        })

    prompt = (
        "단계마다 부모가 가족 앨범에 남기듯 해요체로 아이 보기와 식물 보기 글을 각각 쓰세요. "
        "두 보기의 화자는 모두 부모예요. 아이나 식물이 화자가 되어 말을 하지 않아요. "
        "아이 보기는 아이와 함께한 활동과 관찰을, 식물 보기는 부모가 지켜본 식물의 변화를 중심으로 쓰세요. "
        "부모가 사진첩을 펼쳐 보고 기억에 남길 대목을 고르는 느낌으로, 본문을 회상 한 문단으로 쓰세요. "
        "기록 속 활동이나 변화에서 눈에 들어오는 대목 하나를 중심에 두고, 관련된 다른 기록을 필요할 때 덧붙이세요. "
        "날짜별로 한 문장씩 요약하거나 ‘다음 날’, ‘며칠 뒤’를 연달아 써서 일지를 재현하지 마세요. "
        "실제로 있었던 일은 기록 범위 안에서 쓰되, 사진첩을 지금 살펴보며 드는 생각은 문장에 녹여도 돼요. "
        "recorded_observations가 두 개 이상이거나 plant_look·plant_change가 하나라도 있으면 child_sentences와 plant_sentences를 각각 두 문장 이상, 세 문장까지 쓰세요. "
        "첫 문장은 이 챕터의 중심 장면, 둘째 문장은 그 장면이 눈에 그려지는 모습(plant_look·plant_change에 적힌 잎이 난 자리, 크기, 모양, 색, 키트를 덮은 정도나 사진 속 표정), "
        "셋째 문장은 처음과 나중의 차이나 함께 한 다른 활동이에요. "
        "아이 보기의 둘째 문장은 아이와 함께 들여다본 식물 모습을 쓰고, 아이가 무엇을 느꼈는지는 짓지 않아요. "
        "‘아이와 함께’는 한 챕터에 한 번만 쓰고, 문장마다 ‘~를 관찰했어요’로 끝내지 마세요. "
        "recorded_observations가 하나이고 그 안에 모습 줄도 없을 때만 한 문장으로 끝내요. "
        "두 보기에서 문장을 반복하거나 사진·기록 수를 나열하지 마세요. "
        "plant_look은 그날 사진에서 본 식물 모습 한 줄, plant_change는 지난 기록과 비교한 변화 한 줄이에요. "
        "식물 보기는 이 두 줄에 적힌 구체적인 모습(잎이 난 자리, 크기, 모양, 색, 키트를 덮은 정도)을 살려 쓰고, 적히지 않은 모습은 덧붙이지 마세요. "
        "이 두 줄을 쓴 문장은 그 관찰의 evidence_id를 인용하세요. 두 줄에 나온 수확·솎아내기 같은 행동은 활동 코드가 있을 때만 쓰고, "
        "두 줄이 서로 다르거나 변화 유형과 맞지 않으면 변화 유형을 따르고 그 줄은 쓰지 마세요. "
        "두 줄을 그대로 옮겨 적지 말고, 부모가 사진을 돌아보며 말하듯 지난 일을 말하는 해요체(~었어요)로 다시 쓰세요. "
        "비슷한 줄이 여러 개면 한 장면으로 묶어 처음과 나중의 차이를 보여 주세요(예: 작은 싹 하나가 보이던 키트가 떡잎으로 채워졌어요). "
        "‘씨앗 키트만 보여요’처럼 보이는 것이 적으면 그 모습을 기다리던 마음으로 풀어 쓰되 없는 변화는 만들지 마세요. "
        "아이 보기도 이 모습 하나를 아이와 함께 들여다본 장면으로 엮어 써도 돼요. "
        "child_emotions는 사진 분석이 본 아이 표정 수예요(joy는 웃는 얼굴, surprise는 놀란 얼굴). "
        "joy나 surprise가 1 이상인 챕터에서만 아이 보기에 ‘사진 속 아이가 환하게 웃고 있어요’처럼 사진에 보이는 표정을 쓸 수 있어요. "
        "표정의 이유, 당시 마음, 아이가 한 말은 짓지 마세요. 이 문장은 overview_evidence_id를 인용해요. "
        "활동은 plant(씨앗 심기), water_nutrient(물·영양제 관리), thinning(솎아주기), "
        "observe(관찰), harvest_taste(수확 관련 기록), other(기타)로 기록됩니다. "
        "harvest_taste만으로 수확물을 실제로 먹었다고 단정하지 마세요. other는 구체화하지 마세요. "
        "diary_activities는 저장 일기에서 확인한 활동입니다. drawing은 그림 그리기, drawing_comparison은 그림을 비교해 보기, "
        "photo_comparison은 사진을 비교해 보기, sandwich_making은 샌드위치 만들기, salad_making은 샐러드 만들기, "
        "harvest_cooking은 수확한 재료로 요리하기예요. 이 활동을 챕터의 중심 이야기에 자연스럽게 엮어도 좋아요. "
        "harvest_cooking이 없는 챕터에서는 수확과 요리를 별개의 기록으로 다루세요. "
        "예를 들어 수확 기록과 샌드위치 만들기가 같이 있으면 ‘수확을 남긴 장에 아이와 샌드위치를 만든 이야기도 있어요’처럼 써요. "
        "그 경우에는 ‘수확한 재료로’, ‘키운 작물이 식탁에’, ‘수확의 결실을 맛보았다’처럼 연결하지 마세요. "
        "샌드위치나 샐러드 만들기 코드만으로 재료나 먹었다는 사실을 쓰지 마세요. "
        "수확한 재료를 썼다는 문장은 그 문장에서 harvest_cooking을 인용해야 해요. "
        "harvest_cooking의 날짜는 요리한 날이에요. 수확을 했다고 쓰려면 별도의 harvest_taste 기록을 인용하세요. "
        "recorded_event_dates는 날짜 근거를 담아요. 일기에서 추출한 활동 코드의 빈 날짜 목록은 실제 활동일을 모른다는 뜻이에요. "
        "기록 작성일을 일기 속 활동 날짜로 사용하지 마세요. 날짜가 겹치지 않거나 모르는 활동은 같은 날로 엮지 마세요. "
        "날짜를 매번 쓸 필요는 없어요. 다른 날의 활동은 각각의 기억으로 표현하거나, 한 활동에만 집중해도 좋아요. "
        "‘그날’, ‘같은 날’, ‘~하는 동안’은 실제로 같은 날짜가 확인될 때만 써요. "
        "마지막 한 줄에도 확인되지 않은 동시 발생이나 활동 사이의 인과관계를 넣지 마세요. "
        "변화 유형 sprouted, more_leaves, grew, flowered, similar는 각각 싹, 잎 증가, 성장, 개화, 뚜렷한 변화 없음입니다. "
        "이 앨범은 흙을 쓰지 않는 틔운 미니 수경재배 기록입니다. 흙, 배양토, 화분을 묘사하지 마세요. "
        "step은 기록을 묶는 제목이에요. 활동이나 성장 변화의 근거가 아니에요. "
        "예를 들어 sprout으로 묶였어도 인용한 관찰에 sprouted가 없으면 ‘싹이 났어요’, ‘싹이 튼 날’, ‘싹이 돋았어요’처럼 쓰지 마세요. "
        "이때 plant_look에 싹이 보이면 ‘작은 싹이 올라와 있었어요’처럼 사진에 보인 모습으로 쓰세요. 잎·꽃·크기도 변화 유형이 없으면 같은 방식으로 보인 모습만 써요. "
        "plant, leaf, harvest처럼 다른 단계 이름도 같은 규칙을 따라요. "
        "more_leaves가 없으면 잎이 늘었다고 하지 말고, harvest_taste가 없으면 수확했다고 하지 마세요. "
        "observe만 있다면 함께 살펴본 일이나 사진첩을 돌아보는 이야기로 쓰세요. "
        "각 활동과 변화는 해당 문장에서 인용한 recorded_observations의 코드가 뒷받침해야 해요. "
        "날짜별 활동과 변화 유형에 나온 사실을 우선 쓰세요. 활동 코드와 plant_look·plant_change에 없는 행동이나 도구, 장소, "
        "색, 날씨, 신체 반응은 덧붙이지 마세요. 사진 집계는 장면의 세부를 추론할 근거가 아닙니다. "
        "가족이 함께 돌본 분위기는 ‘아이와 함께’처럼 자연스럽게 표현해도 좋아요. 아이 혼자 특정 행동을 했다고 단정하지 마세요. "
        "솎아주기는 ‘솎아주기를 했어요’까지만 묘사하세요. 골라낸 잎의 위치나 이유를 덧붙이지 마세요. "
        "문장 수를 채우려고 근거에 없는 사실을 만들지 마세요. 이름, 대화, 감정이나 사건을 지어내지 마세요. "
        "본문은 해요체로 쓰세요. child_sentences와 plant_sentences의 각 항목에 문장 하나와 그 문장을 뒷받침하는 evidence_ids를 넣어요. "
        "같은 챕터의 recorded_observations에 들어 있는 evidence_id만 그대로 인용하세요. "
        "여러 활동이 한 문장에 있으면 각 활동에 해당하는 근거를 모두 참조하세요. "
        "개별 활동 없이 챕터 전체를 돌아보는 문장에는 overview_evidence_id를 사용할 수 있어요. "
        "‘수확을 마친 기록을 보니’ 같은 문장도 실제 활동을 말하므로 overview가 아니라 수확 기록의 ID를 쓰세요. "
        "마지막 한 줄에는 본문에 이미 나온 내용이라도 활동, 성장 변화, 당시 감정이나 날짜를 다시 적지 마세요. "
        "‘함께 관찰한 잎이 자랐네요’처럼 사건을 되풀이하지 말고, ‘이 페이지는 오래 펼쳐 두고 싶어요’처럼 지금 사진첩을 돌아보는 느낌만 써요. "
        "기록된 활동과 변화를 날짜순으로 ‘~했어요. 다음 날 ~했어요. 며칠 뒤 ~했어요’처럼 나열하지 마세요. "
        "이 챕터에서만 볼 수 있는 장면(plant_look·plant_change의 모습, 사진 속 표정, 이 챕터의 활동)을 중심에 두세요. 기록에 영양제가 없으면 영양제를 쓰지 마세요. "
        "‘성장 과정을 지켜봤어요’, ‘차곡차곡 쌓여가요’, ‘성장의 기록’, ‘생명력을 배워요’, ‘소중한 추억’, ‘한눈에 들어와요’, "
        "‘한 장씩 넘기다 보니’, ‘자꾸 눈이 멈춰요’, ‘생명의 신비’, ‘작은 생명’, ‘결실’처럼 어느 챕터에나 붙일 수 있는 표현은 쓰지 마세요. "
        "입력에 없는 사실은 예시에서도 가져오지 마세요. "
        "아이의 반응, 부모가 당시 느꼈던 감정, 활동의 결과나 원인은 기록에 없으면 쓰지 마세요(사진 속 표정은 위 규칙대로 쓸 수 있어요). "
        "child_closing과 plant_closing에는 사진 아래에 붙일 짧은 여운 문장을 각각 한 줄 쓰세요. "
        "마지막 줄도 부모의 말투로 기록을 되돌아보거나 앨범에 남기는 의미를 담으세요. 본문과 마지막 줄 모두 ‘~요’로 끝내고 ‘~니다’로 끝내지 마세요. "
        "예시 톤은 '작은 변화도 오래 기억해 두고 싶어요.', '사소한 순간들이 모여 우리의 계절이 돼요.'예요. "
        "예시 문장을 그대로 복제하거나 본문을 반복하지 마세요. 두 시점의 마지막 줄을 다르게 쓰세요. "
        "기록에 없는 웃음, 날씨, 나들이 같은 이야기를 마지막 줄에서도 덧붙이지 마세요. "
        "마지막 줄에는 아이의 눈빛, 손길, 표정, 마음을 쓰지 말고 부모 자신의 마음만 써요. 위에서 쓰지 말라고 한 표현은 마지막 줄에서도 쓰지 마세요. "
        "이번 요청에 포함된 step마다 한 챕터를 만들고 step 값은 그대로 유지하세요.\n"
    )
    config = types.GenerateContentConfig(
        temperature=0.2,
        response_mime_type="application/json",
        response_schema=AlbumText,
    )
    accepted_parts: dict[str, dict[str, str]] = {step: {} for step in grouped}
    feedback = ""
    for attempt in range(2):
        if attempt:
            album = _album_ref(state["uid"], state["cultivation_id"]).get().to_dict() or {}
            if (
                album.get("status") != "building"
                or album.get("build_id") != state["build_id"]
                or account_deletion_pending(state["uid"])
            ):
                return {"active": False}

        pending = [entry for entry in context if len(accepted_parts[entry["step"]]) < 4]
        response = get_gemini_client().models.generate_content(
            model=get_album_gemini_model(),
            contents=prompt + json.dumps(pending, ensure_ascii=False) + feedback,
            config=config,
        )
        try:
            if response.parsed is None:
                raise AlbumValidationError("STRUCTURED_RESPONSE_MISSING", "Return the required structured chapters.")
            requested = {entry["step"] for entry in pending}
            returned = [item.step for item in response.parsed.chapters]
            # 이미 통과한 챕터가 같이 와도 무시한다. 다시 요청한 챕터가 빠지거나 중복되거나, 앨범에 없는 단계가 오면 오류다.
            requested_returned = [step for step in returned if step in requested]
            if (
                any(step not in grouped for step in returned)
                or set(requested_returned) != requested
                or len(requested_returned) != len(requested)
            ):
                raise AlbumValidationError("CHAPTER_SET_MISMATCH", "Return every input step once, without missing, unexpected, or duplicate chapters.")
            by_step = {item.step: item for item in response.parsed.chapters if item.step in requested}
        except AlbumValidationError as exc:
            logger.warning("Album caption validation failed (attempt %s): %s", attempt + 1, exc.code)
            if attempt:
                raise
            feedback = f"\n이전 응답은 검증에 실패했어요: {exc}"
            continue

        failures: list[tuple[str, str, AlbumValidationError]] = []
        for step, chapter in by_step.items():
            accepted = accepted_parts[step]
            views = (
                ("child", chapter.child_sentences, chapter.child_closing),
                ("plant", chapter.plant_sentences, chapter.plant_closing),
            )
            for view, sentences, closing in views:
                body_field, closing_field = f"{view}_sentences", f"{view}_closing"
                if body_field not in accepted:
                    try:
                        accepted[body_field] = _render_album_body(sentences, evidence_by_step[step], dates_by_step[step])
                    except AlbumValidationError as exc:
                        failures.append((step, body_field, exc))
                if closing_field not in accepted:
                    try:
                        accepted[closing_field] = _render_album_closing(closing)
                    except AlbumValidationError as exc:
                        failures.append((step, closing_field, exc))

        for step, field, exc in failures:
            logger.warning(
                "Album caption validation failed (attempt %s, %s/%s): %s",
                attempt + 1, step, field, exc.code,
            )
        if not failures:
            break
        if attempt:
            # 구조는 정상인데 문구 검증이 또 실패한 필드만 서버 기본 문구로 채운다. 통과한 본문·여운 문장은 그대로 둔다.
            for step, field, exc in failures:
                accepted_parts[step][field] = _fallback_part(step, field, evidence_by_step[step], dates_by_step[step], exc)
            break
        feedback = (
            "\n아래 보기에서 실패한 내용만 다음 규칙대로 바로잡으세요. "
            "이번 입력에 들어 있는 챕터만 반환하고 각 챕터의 본문과 여운 문장 필드는 유지하세요. "
            "본문이나 여운 문장 중 한쪽만 실패하면 실패한 필드만 고쳐요. "
            "여운 문장은 단계나 관찰을 다시 적지 말고 사진첩을 현재 다시 보는 말로 끝내세요. "
            "정확히 인용하기 어렵다면 근거가 있는 사실 하나만 쓰거나, 관찰 근거가 없으면 "
            "overview_evidence_id를 인용해 구체적인 활동이나 변화 없이 앨범을 돌아보세요. "
            "수확과 요리는 각각 근거가 있을 때만 쓰고 이름, 재료, 시식을 추정하지 마세요.\n"
            + "\n".join(f"- {step}/{field}: {exc}" for step, field, exc in failures)
        )

    chapters = []
    for step in sorted(grouped, key=STEP_ORDER.__getitem__):
        records = grouped[step]
        photos = [
            photo
            for record in records
            for photo in record.get("photos", [])
            if photo.get("usable") is not False and photo.get("path")
        ]
        record_dates = [str(record.get("record_date", "")) for record in records]
        accepted = accepted_parts[step]
        chapter = {
            "step": step,
            "record_ids": [record["record_id"] for record in records],
            "first_date": min(record_dates),
            "last_date": max(record_dates),
            "child_text": accepted["child_sentences"] + "\n\n" + accepted["child_closing"],
            "plant_text": accepted["plant_sentences"] + "\n\n" + accepted["plant_closing"],
        }
        child_photo = _best_photo(photos, child=True)
        plant_photo = _best_photo(photos, plant=True)
        if child_photo:
            chapter["child_photo"] = child_photo
        if plant_photo:
            chapter["plant_photo"] = plant_photo
        chapters.append(chapter)
    return {"chapters": chapters}


def _best_photo(photos: list[dict[str, Any]], *, child: bool = False, plant: bool = False) -> str | None:
    candidates = []
    for photo in photos:
        if child and photo.get("subject") not in {"child", "both"}:
            continue
        if plant and photo.get("plant_closeup") is not True:
            continue
        score = float(photo.get("sharpness", 0))
        if child and photo.get("child_emotion") in {"joy", "surprise"}:
            score += 1
        candidates.append((score, -int(photo.get("index", 0)), str(photo["path"])))
    return max(candidates, default=(0, 0, ""))[2] or None


def assemble_album(state: AlbumState) -> dict[str, Any]:
    records = state["records"]
    photos = [
        photo
        for record in records
        for photo in record.get("photos", [])
        if photo.get("usable") is not False and photo.get("path")
    ]
    child_photos = [photo for photo in photos if photo.get("subject") in {"child", "both"}]
    plant_photos = [photo for photo in photos if photo.get("plant_closeup") is True]
    plant_sequence = list(dict.fromkeys(str(photo["path"]) for photo in plant_photos))
    album: dict[str, Any] = {
        "status": "done",
        "chapters": state["chapters"],
        "plant_sequence": plant_sequence,
        "done_at": firestore.SERVER_TIMESTAMP,
        "dispatch_status": firestore.DELETE_FIELD,
        "dispatch_lease_until": firestore.DELETE_FIELD,
    }
    if child_photos:
        album["cover_child"] = {"first": child_photos[0]["path"], "last": child_photos[-1]["path"]}
    if plant_photos:
        album["cover_plant"] = {"first": plant_photos[0]["path"], "last": plant_photos[-1]["path"]}
    return {"album": album}


def save_album(state: AlbumState) -> dict[str, Any]:
    values = state["album"]
    updates = {
        **values,
        "cover_child": values.get("cover_child", firestore.DELETE_FIELD),
        "cover_plant": values.get("cover_plant", firestore.DELETE_FIELD),
    }
    saved = _write_if_building(state, updates)
    return {"active": saved}


def _after_load(state: AlbumState) -> str:
    return "collect" if state.get("active") else "end"


def _builder():
    graph = StateGraph(AlbumState)
    graph.add_node("load_context", load_context)
    graph.add_node("collect_records", collect_records)
    graph.add_node("write_chapters", write_chapters)
    graph.add_node("assemble_album", assemble_album)
    graph.add_node("save_album", save_album)
    graph.set_entry_point("load_context")
    graph.add_conditional_edges("load_context", _after_load, {"collect": "collect_records", "end": END})
    graph.add_conditional_edges(
        "collect_records",
        lambda s: "write" if s.get("active") else "end",
        {"write": "write_chapters", "end": END},
    )
    graph.add_conditional_edges(
        "write_chapters",
        lambda s: "assemble" if s.get("active") else "end",
        {"assemble": "assemble_album", "end": END},
    )
    graph.add_edge("assemble_album", "save_album")
    return graph.compile()


album_graph = _builder()
