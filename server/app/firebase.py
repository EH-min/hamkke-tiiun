import os

import firebase_admin


def get_firebase_app() -> firebase_admin.App:
    try:
        return firebase_admin.get_app()
    except ValueError:
        project_id = os.getenv("GCP_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
        bucket = os.getenv("STORAGE_BUCKET") or os.getenv("FIREBASE_STORAGE_BUCKET")
        options = {"projectId": project_id} if project_id else {}
        if bucket:
            options["storageBucket"] = bucket
        return firebase_admin.initialize_app(options=options)
