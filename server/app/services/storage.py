from functools import lru_cache
import os

from firebase_admin import storage
from google.api_core.exceptions import NotFound, PreconditionFailed

from app.firebase import get_firebase_app


@lru_cache(maxsize=1)
def get_storage_bucket():
    bucket_name = os.getenv("STORAGE_BUCKET") or os.getenv("FIREBASE_STORAGE_BUCKET")
    if not bucket_name:
        raise RuntimeError("STORAGE_BUCKET is required for photo operations")
    return storage.bucket(name=bucket_name, app=get_firebase_app())


def object_generation(path: str) -> str | None:
    blob = get_storage_bucket().blob(path)
    try:
        blob.reload()
    except NotFound:
        return None
    return str(blob.generation) if blob.generation is not None else None


def delete_photos(objects: list[dict[str, str]]) -> None:
    if not objects:
        return
    for item in objects:
        path = item["path"]
        generation = item.get("generation") or object_generation(path)
        if not generation:
            # Nothing exists at this legacy path to remove.
            continue
        try:
            blob = get_storage_bucket().blob(path)
            blob.delete(if_generation_match=int(generation))
        except NotFound:
            pass
        except PreconditionFailed:
            # A newer object now occupies this path; never delete it as stale cleanup.
            pass
