from firebase_admin import auth
from google.api_core.exceptions import NotFound

from app.firebase import get_firebase_app
from app.firestore import get_firestore_client
from app.services.storage import get_storage_bucket


def delete_account(uid: str) -> None:
    """Delete all user-owned Storage and Firestore data, then the Auth account.

    Auth is deleted last so a caller can retry after a partial infrastructure
    failure using the same still-valid ID token.
    """
    prefix = f"users/{uid}/"
    bucket = get_storage_bucket()
    for listed_blob in bucket.list_blobs(prefix=prefix):
        generation = listed_blob.generation
        if generation is None:
            listed_blob.reload()
            generation = listed_blob.generation
        if generation is None:
            raise RuntimeError("Storage object generation is unavailable")
        try:
            bucket.blob(listed_blob.name).delete(if_generation_match=int(generation))
        except NotFound:
            # A concurrent cleanup already removed this exact object.
            continue

    client = get_firestore_client()
    user_ref = client.collection("users").document(uid)
    client.recursive_delete(user_ref, chunk_size=400)

    try:
        auth.delete_user(uid, app=get_firebase_app())
    except auth.UserNotFoundError:
        # Makes retries safe if the Auth deletion succeeded but its response was lost.
        pass
