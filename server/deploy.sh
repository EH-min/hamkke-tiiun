#!/usr/bin/env bash
set -euo pipefail

# 사용법:
#   SERVICE_ACCOUNT=tiiun-api-runner@<PROJECT_ID>.iam.gserviceaccount.com ./server/deploy.sh
# 선택 환경 변수:
#   GCP_PROJECT (기본: 현재 gcloud config project)
#   GCP_REGION (기본: asia-northeast3)
#   SERVICE_NAME (기본: together-tiiun-api)
#   MIN_INSTANCES (기본: 0, 시연 때는 1 권장)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GCP_PROJECT="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
GCP_REGION="${GCP_REGION:-asia-northeast3}"
SERVICE_NAME="${SERVICE_NAME:-together-tiiun-api}"
MIN_INSTANCES="${MIN_INSTANCES:-0}"

if [[ -z "$GCP_PROJECT" || "$GCP_PROJECT" == "(unset)" ]]; then
  echo "오류: GCP_PROJECT를 지정하거나 'gcloud config set project <PROJECT_ID>'를 먼저 실행하세요." >&2
  exit 1
fi

ARGS=(
  run deploy "$SERVICE_NAME"
  --source "$SCRIPT_DIR"
  --project "$GCP_PROJECT"
  --region "$GCP_REGION"
  --allow-unauthenticated
  --min-instances "$MIN_INSTANCES"
  --timeout 120
  --set-env-vars "GCP_PROJECT=${GCP_PROJECT},GCP_REGION=${GCP_REGION},TZ=Asia/Seoul"
)

if [[ -n "${SERVICE_ACCOUNT:-}" ]]; then
  ARGS+=(--service-account "$SERVICE_ACCOUNT")
else
  echo "경고: SERVICE_ACCOUNT가 비어 있습니다. check_revoked=True 토큰 검증을 위해 roles/firebaseauth.viewer 권한이 있는 서비스 계정을 지정하는 것을 권장합니다." >&2
fi

gcloud "${ARGS[@]}"

SERVICE_URL="$(gcloud run services describe "$SERVICE_NAME" --project "$GCP_PROJECT" --region "$GCP_REGION" --format='value(status.url)')"
echo ""
echo "배포 완료! API_BASE_URL=${SERVICE_URL}"
