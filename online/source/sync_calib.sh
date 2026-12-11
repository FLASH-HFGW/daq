#!/bin/bash

set -euo pipefail

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Ottengo il token..."
export RCLONE_CONFIG_FLASH_BEARER_TOKEN=$(/home/cold/daq/online/source/get_storage_token.py)

if [ -z "$RCLONE_CONFIG_FLASH_BEARER_TOKEN" ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ERRORE: token vuoto, aborto."
    exit 1
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Avvio sync calib..."
rclone sync /home/cold/data/calib/ flash:data/LNF/calib/ \
    --no-check-certificate \
    --log-file=/home/cold/daq/online/logs/sync_calib.log \
    --log-level INFO

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Sync completato."
