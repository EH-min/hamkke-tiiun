from firebase_admin import storage
from google.api_core.exceptions import NotFound

from app.settings import get_setting
from app.firebase import get_firebase_app


def delete_photos(paths: list[str]) -> None:
    if not paths:
        return
    bucket_name = get_setting("STORAGE_BUCKET")
    bucket = storage.bucket(name=bucket_name or None, app=get_firebase_app())
    for path in paths:
        try:
            bucket.blob(path).delete(if_generation_match=None)
        except NotFound:
            pass
