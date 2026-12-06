#!/bin/bash

source ../bra_db_profile.sh

python3 compare_bra_db.py \
  --before-db bra_db_v4_6_backup \
  --after-db bra_db_v4_6 \
  --host localhost \
  --port 5432 \
  --user "$BRA_DB_USER" \
  --password "$BRA_DB_PASSWORD" \
  "$@"
