#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ID="${1:-${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}}"
if [[ -z "$PROJECT_ID" || "$PROJECT_ID" == "(unset)" ]]; then
  echo "Usage: bash firebase/deploy_rules.sh <GCP_PROJECT_ID>" >&2
  exit 1
fi

bash "$SCRIPT_DIR/enable_storage_firestore_rules.sh" "$PROJECT_ID"
firebase deploy \
  --only firestore:rules,storage \
  --config "$SCRIPT_DIR/firebase.json" \
  --project "$PROJECT_ID"
