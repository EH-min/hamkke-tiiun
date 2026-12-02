from functools import lru_cache
import os

from firebase_admin import storage
from google.api_core.exceptions import NotFound

from app.firebase import get_firebase_app


@lru_cache(maxsize=1)
def get_storage_bucket():
    bucket_name = os.getenv("STORAGE_BUCKET") or os.getenv("FIREBASE_STORAGE_BUCKET")
    if not bucket_name:
        raise RuntimeError("STORAGE_BUCKET is required for photo operations")
    return storage.bucket(name=bucket_name, app=get_firebase_app())


def object_exists(path: str) -> bool:
    return get_storage_bucket().blob(path).exists()


def delete_photos(paths: list[str]) -> None:
    if not paths:
        return
    for path in paths:
        try:
            blob = get_storage_bucket().blob(path)
            blob.reload()
            blob.delete(if_generation_match=blob.generation)
        except NotFound:
            pass
