from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth

from app.firebase import get_firebase_app
from app.services.account_deletion import account_deletion_pending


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
    except (ValueError, auth.InvalidIdTokenError, auth.UserDisabledError, auth.UserNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Firebase ID token is invalid or expired."},
        ) from None
    try:
        if account_deletion_pending(decoded["uid"]):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "ACCOUNT_DELETION_PENDING",
                    "message": "계정 삭제가 진행 중입니다.",
                },
            )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "ACCOUNT_STATE_UNAVAILABLE",
                "message": "계정 상태를 확인할 수 없습니다. 잠시 후 다시 시도해 주세요.",
            },
        ) from None
    return {"uid": decoded["uid"]}


def require_deletion_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
) -> dict[str, Any]:
    """Accept a still-valid token for idempotent DELETE /me retries.

    The account may already have been deleted, which makes revocation checking
    reject a retry even though its signed token is still valid.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHENTICATED", "message": "Firebase ID token is required."},
        )
    app = get_firebase_app()
    try:
        decoded = auth.verify_id_token(
            credentials.credentials,
            app=app,
            check_revoked=True,
        )
    except auth.UserNotFoundError:
        # Auth deletion revokes the account before the delayed data sweep. Only
        # an existing tombstone allows a still-valid token to retry DELETE /me.
        try:
            decoded = auth.verify_id_token(
                credentials.credentials,
                app=app,
                check_revoked=False,
            )
        except (ValueError, auth.InvalidIdTokenError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_TOKEN", "message": "Firebase ID token is invalid or expired."},
            ) from None
        try:
            pending = account_deletion_pending(decoded["uid"])
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "ACCOUNT_STATE_UNAVAILABLE",
                    "message": "계정 상태를 확인할 수 없습니다. 잠시 후 다시 시도해 주세요.",
                },
            ) from None
        if pending:
            return {"uid": decoded["uid"]}
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Firebase ID token is invalid or expired."},
        ) from None
    except (ValueError, auth.InvalidIdTokenError, auth.UserDisabledError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Firebase ID token is invalid or expired."},
        ) from None
    uid = decoded["uid"]
    return {"uid": uid}
