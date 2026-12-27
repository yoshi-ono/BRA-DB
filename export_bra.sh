#!/bin/bash

source ../bra_db_profile.sh

MODE=""
while true; do
  read -r -p "モードを選択してください [1:リスト / 2:エクスポート]: " MODE
  case "$MODE" in
    1|2)
      break
      ;;
    *)
      echo "1 か 2 を入力してください。"
      ;;
  esac
done

CMD_ARGS=()

if [ "$MODE" = "1" ]; then
  LIST_KIND=""
  while true; do
    read -r -p "リスト種別を選択してください [p: projects / n: nodes] (既定: p): " LIST_KIND
    LIST_KIND=${LIST_KIND:-p}
    case "$LIST_KIND" in
      p|n)
        if [ "$LIST_KIND" = "p" ]; then
          LIST_KIND="projects"
        else
          LIST_KIND="nodes"
        fi
        CMD_ARGS=(--list "$LIST_KIND")
        if [ "$LIST_KIND" = "nodes" ]; then
          read -r -p "project_id を指定してください（空欄で全プロジェクト）: " PROJECT_ID
          if [ -n "$PROJECT_ID" ]; then
            CMD_ARGS+=(--project_id "$PROJECT_ID")
          fi
          read -r -p "Requirement（R.）のみに絞り込みますか？ 既定は全node_role [y/N]: " REQUIREMENT_ONLY
          case "$REQUIREMENT_ONLY" in
            y|Y)
              CMD_ARGS+=(--role Requirement)
              ;;
          esac
        fi
        break
        ;;
      *)
        echo "p か n を入力してください。"
        ;;
    esac
  done
else
  FORMAT=""
  while true; do
    read -r -p "出力形式を選択してください [1:CSV / 2:JSON / 3:BRAシート]: " FORMAT
    case "$FORMAT" in
      1)
        FORMAT="csv"
        break
        ;;
      2)
        FORMAT="json"
        break
        ;;
      3)
        FORMAT="bra_sheets"
        break
        ;;
      *)
        echo "1、2、または3を入力してください。"
        ;;
    esac
  done

  read -r -p "project_id を指定してください（空欄で全プロジェクト）: " PROJECT_ID
  if [ -n "$PROJECT_ID" ]; then
    CMD_ARGS=(--project_id "$PROJECT_ID")
    read -r -p "subtree_root の Node ID を指定してください（空欄でプロジェクト全体）: " SUBTREE_ROOT
    if [ -n "$SUBTREE_ROOT" ]; then
      CMD_ARGS+=(--subtree_root "$SUBTREE_ROOT")
    fi
  else
    CMD_ARGS=(--all)
  fi
  CMD_ARGS+=(--format "$FORMAT")
fi

python3 export_bra_nodes.py \
  "${CMD_ARGS[@]}" \
  --out ./export \
  --host "$BRA_DB_HOST" \
  --port "$BRA_DB_PORT" \
  --dbname "$BRA_DB_NAME" \
  --user "$BRA_DB_USER" \
  --password "$BRA_DB_PASSWORD"
