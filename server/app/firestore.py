from functools import lru_cache

from firebase_admin import firestore

from app.firebase import get_firebase_app


@lru_cache(maxsize=1)
def get_firestore_client():
    return firestore.client(app=get_firebase_app())
