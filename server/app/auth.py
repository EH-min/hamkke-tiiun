from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth

from app.firebase import get_firebase_app


bearer_scheme = HTTPBearer(auto_error=False)


def require_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
) -> dict[str, Any]:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHENTICATED", "message": "Firebase ID token is required."},
        )

    app = get_firebase_app()
    try:
        decoded = auth.verify_id_token(credentials.credentials, app=app, check_revoked=True)
    except (ValueError, auth.InvalidIdTokenError, auth.UserDisabledError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Firebase ID token is invalid or expired."},
        ) from None
    return {"uid": decoded["uid"]}
