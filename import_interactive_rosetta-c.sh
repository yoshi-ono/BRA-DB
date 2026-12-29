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
  --dir ./import/rosetta-c \
  --project_kind bra \
  --project_id ROSETTA-C_SAMPLE \
  --roi_circuit_id "ROSETTA-C_SAMPLE" \
  --tlf "ROSETTA-C出力の試験登録" \
  --contributor "Kei Shimoyama" \
  --host "$BRA_DB_HOST" \
  --port "$BRA_DB_PORT" \
  --dbname "$BRA_DB_NAME" \
  --user "$BRA_DB_USER" \
  --password "$BRA_DB_PASSWORD" \
  "${replace_option[@]}" \
  "${allow_shrink_option[@]}"
