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
          read -r -p "全node_roleを出力しますか？ 既定は Requirement（R.）のみ [y/N]: " ALL_ROLES
          case "$ALL_ROLES" in
            y|Y)
              CMD_ARGS+=(--all_roles)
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
  read -r -p "project_id を指定してください（空欄で全プロジェクト）: " PROJECT_ID
  if [ -n "$PROJECT_ID" ]; then
    CMD_ARGS=(--project_id "$PROJECT_ID")
  else
    CMD_ARGS=(--all)
  fi
fi

python3 export_bra_nodes.py \
  "${CMD_ARGS[@]}" \
  --out ./export \
  --host localhost \
  --port 5432 \
  --dbname bra_db_v4_5 \
  --user "$BRA_DB_USER" \
  --password "$BRA_DB_PASSWORD"
