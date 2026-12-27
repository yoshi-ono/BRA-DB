#!/bin/bash

source ../bra_db_profile.sh

read -r -p "既存のプロジェクトを置き換えますか？ [y/N]: " replace_answer

replace_option=()
allow_shrink_option=()
case "$replace_answer" in
  y|Y|yes|YES)
    replace_option=(--replace)
    read -r -p "既存データより少ない件数で置き換えることを許可しますか？ [y/N]: " allow_shrink_answer
    case "$allow_shrink_answer" in
      y|Y|yes|YES)
        allow_shrink_option=(--allow_shrink)
        ;;
    esac
    ;;
esac

python3 import_bra_project.py \
  --dir ./import/bif \
  --project_kind bif \
  --project_id YS24LongitudinallySegmentedDistalCA1andPeriphery \
  --roi_circuit_id "対象脳領域のCircuit ID" \
  --tlf "TLFの説明" \
  --contributor "Yudai Suzuki" \
  --host "$BRA_DB_HOST" \
  --port "$BRA_DB_PORT" \
  --dbname "$BRA_DB_NAME" \
  --user "$BRA_DB_USER" \
  --password "$BRA_DB_PASSWORD" \
  "${replace_option[@]}" \
  "${allow_shrink_option[@]}"
