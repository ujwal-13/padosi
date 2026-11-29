#!/usr/bin/env bash
# Keep no data: wipe what local Dograh stored about finished web calls (transcripts, logs, context, recordings).
# Audio upload is already off (ENABLE_CALL_RECORDING_UPLOAD=false in .env); this removes the transcript file and the
# per-run logs/context Dograh still writes. Run by the Padosi agent ~30 s after each hang-up, or by hand.
set -euo pipefail
cd "$(dirname "$0")"
docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q -c "
  UPDATE workflow_runs SET logs = '{}'::json, gathered_context = '{}'::json, initial_context = '{}'::json,
         annotations = '{}'::json, transcript_url = NULL, recording_url = NULL
   WHERE mode = 'smallwebrtc' AND (logs::text <> '{}' OR initial_context::text <> '{}' OR transcript_url IS NOT NULL OR recording_url IS NOT NULL);
  DELETE FROM workflow_run_text_sessions;" >/dev/null
docker compose exec -T minio sh -c 'rm -rf /data/voice-audio/transcripts /data/voice-audio/recordings' >/dev/null 2>&1 || true
echo "purged $(date +%H:%M:%S)"
