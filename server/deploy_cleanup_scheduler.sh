#!/usr/bin/env bash
set -euo pipefail

GCP_PROJECT="${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
GCP_REGION="${GCP_REGION:-asia-northeast3}"
SERVICE_NAME="${SERVICE_NAME:-together-tiiun-api}"
SCHEDULER_SERVICE_ACCOUNT="${TASKS_SA_EMAIL:-}"
JOB_NAME="${ACCOUNT_CLEANUP_JOB_NAME:-account-deletion-cleanup}"

if [[ -z "$GCP_PROJECT" || "$GCP_PROJECT" == "(unset)" ]]; then
  echo "Set GCP_PROJECT or select a gcloud project first." >&2
  exit 1
fi
if [[ -z "$SCHEDULER_SERVICE_ACCOUNT" ]]; then
  echo "Set TASKS_SA_EMAIL to the Cloud Scheduler/Tasks caller service account." >&2
  exit 1
fi

WORKER_URL="${WORKER_URL:-$(gcloud run services describe "$SERVICE_NAME" \
  --project "$GCP_PROJECT" --region "$GCP_REGION" --format='value(status.url)')}"
if [[ -z "$WORKER_URL" ]]; then
  echo "Set WORKER_URL or deploy the Cloud Run service first." >&2
  exit 1
fi
while [[ "$WORKER_URL" == */ ]]; do
  WORKER_URL="${WORKER_URL%/}"
done

SCHEDULER_ARGS=(
  --project "$GCP_PROJECT"
  --location "$GCP_REGION"
  --schedule "0 3 * * *"
  --time-zone "Asia/Seoul"
  --uri "${WORKER_URL%/}/tasks/cleanup"
  --http-method POST
  --message-body '{}'
  --oidc-service-account-email "$SCHEDULER_SERVICE_ACCOUNT"
  --oidc-token-audience "$WORKER_URL"
  --attempt-deadline 120s
)

if gcloud scheduler jobs describe "$JOB_NAME" --project "$GCP_PROJECT" \
  --location "$GCP_REGION" >/dev/null 2>&1; then
  gcloud scheduler jobs update http "$JOB_NAME" "${SCHEDULER_ARGS[@]}"
else
  gcloud scheduler jobs create http "$JOB_NAME" "${SCHEDULER_ARGS[@]}"
fi
