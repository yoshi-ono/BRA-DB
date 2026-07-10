#!/bin/bash

source ../bra_db_profile.sh

python3 import_bra_project.py \
  --dir ../csv \
  --project_id YT25ITcAssociativeMemory \
  --roi_circuit_id "対象脳領域のCircuit ID" \
  --tlf "TLFの説明" \
  --contributor "Yoshimasa Tawatsuji" \
  --host localhost \
  --port 5432 \
  --dbname test_bra_db_v4 \
  --user $BRA_DB_USER \
  --password $BRA_DB_PASSWORD \
  --wb_host localhost \
  --wb_port 5432 \
  --wb_dbname wholebif_rdb \
  --wb_user $WB_USER \
  --wb_password $WB_PASSWORD
