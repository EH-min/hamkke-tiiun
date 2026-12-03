import json
from collections import Counter
from typing import Any, Literal, TypedDict

from google.cloud import firestore
from google.genai import types
from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from app.firestore import get_firestore_client
from app.services.account_deletion import account_deletion_pending
from app.services.gemini import get_gemini_client, get_gemini_model


class ChapterText(BaseModel):
    step: Literal["plant", "wait", "sprout", "leaf", "harvest", "extra"]
    child_text: str = Field(min_length=1, max_length=500)
    plant_text: str = Field(min_length=1, max_length=500)


class AlbumText(BaseModel):
    chapters: list[ChapterText] = Field(max_length=6)


class AlbumState(TypedDict, total=False):
    uid: str
    cultivation_id: str
    build_id: str
    harvested_at: str
    harvest_confirmed_at: Any
    active: bool
    records: list[dict[str, Any]]
    grouped_records: dict[str, list[dict[str, Any]]]
    chapters: list[dict[str, Any]]
    album: dict[str, Any]


STEP_ORDER = {"plant": 0, "wait": 1, "sprout": 2, "leaf": 3, "harvest": 4, "extra": 5}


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


def write_chapters(state: AlbumState) -> dict[str, Any]:
    grouped = state["grouped_records"]
    context = []
    for step in sorted(grouped, key=STEP_ORDER.__getitem__):
        subjects: Counter[str] = Counter()
        emotions: Counter[str] = Counter()
        closeup_count = 0
        photo_count = 0
        dates = []
        for record in grouped[step]:
            dates.append(str(record.get("record_date", "")))
            for photo in record.get("photos", []):
                if photo.get("usable") is False:
                    continue
                photo_count += 1
                subjects[str(photo.get("subject") or "unknown")] += 1
                emotions[str(photo.get("child_emotion") or "unknown")] += 1
                closeup_count += int(photo.get("plant_closeup") is True)
        context.append({
            "step": step,
            "record_count": len(grouped[step]),
            "first_date": min(dates),
            "last_date": max(dates),
            "photo_count": photo_count,
            "subjects": dict(subjects),
            "child_emotions": dict(emotions),
            "plant_closeup_count": closeup_count,
        })

    prompt = (
        "Write short child-perspective and plant-perspective album captions in Korean for each supplied step. "
        "Use only the structured dates, steps, and photo observations below. Do not invent events, activities, "
        "emotions, growth facts, or names. Return one chapter per supplied step and preserve each step value.\n"
        + json.dumps(context, ensure_ascii=False)
    )
    response = get_gemini_client().models.generate_content(
        model=get_gemini_model(),
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=AlbumText,
        ),
    )
    if response.parsed is None:
        raise ValueError("Gemini returned no structured album chapters.")
    by_step = {item.step: item for item in response.parsed.chapters}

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
        text = by_step.get(step)
        chapter = {
            "step": step,
            "record_ids": [record["record_id"] for record in records],
            "first_date": min(record_dates),
            "last_date": max(record_dates),
            "child_text": text.child_text if text else "함께 남긴 기록을 다시 살펴봐요.",
            "plant_text": text.plant_text if text else "식물과 함께한 시간을 돌아봐요.",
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
    graph.add_edge("write_chapters", "assemble_album")
    graph.add_edge("assemble_album", "save_album")
    return graph.compile()


album_graph = _builder()
