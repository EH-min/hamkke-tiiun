#!/usr/bin/env bash
set -euo pipefail

# 사용법:
#   ./server/deploy.sh
# 선택 환경 변수:
#   GCP_PROJECT (기본: 현재 gcloud config project)
#   GCP_REGION (기본: asia-northeast3)
#   SERVICE_NAME (기본: together-tiiun-api)
#   SERVICE_ACCOUNT (기본: tiiun-api-runner@${GCP_PROJECT}.iam.gserviceaccount.com)
#   MIN_INSTANCES (기본: 1, 비용 절약이 필요할 때만 0)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GCP_PROJECT="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
GCP_REGION="${GCP_REGION:-asia-northeast3}"
SERVICE_NAME="${SERVICE_NAME:-together-tiiun-api}"
MIN_INSTANCES="${MIN_INSTANCES:-1}"

if [[ -z "$GCP_PROJECT" || "$GCP_PROJECT" == "(unset)" ]]; then
  echo "오류: GCP_PROJECT를 지정하거나 'gcloud config set project <PROJECT_ID>'를 먼저 실행하세요." >&2
  exit 1
fi

SERVICE_ACCOUNT="${SERVICE_ACCOUNT:-tiiun-api-runner@${GCP_PROJECT}.iam.gserviceaccount.com}"
if [[ -z "$SERVICE_ACCOUNT" ]]; then
  echo "오류: SERVICE_ACCOUNT가 비어 있습니다." >&2
  exit 1
fi

gcloud run deploy "$SERVICE_NAME" \
  --source "$SCRIPT_DIR" \
  --project "$GCP_PROJECT" \
  --region "$GCP_REGION" \
  --allow-unauthenticated \
  --service-account "$SERVICE_ACCOUNT" \
  --min-instances "$MIN_INSTANCES" \
  --timeout 120 \
  --update-env-vars "GCP_PROJECT=${GCP_PROJECT},GCP_REGION=${GCP_REGION},TZ=Asia/Seoul"

SERVICE_URL="$(gcloud run services describe "$SERVICE_NAME" --project "$GCP_PROJECT" --region "$GCP_REGION" --format='value(status.url)')"
echo ""
echo "배포 완료! API_BASE_URL=${SERVICE_URL}"
