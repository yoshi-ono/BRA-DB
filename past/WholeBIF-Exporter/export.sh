#!/bin/bash

source ../../wholebif_rdb_profile.sh

python export_wholebif_to_xlsx.py \
    --template ./xlsx/EmptyWholeBIF.xlsx \
    --output   ./xlsx/EmptyWholeBIF_RDB_exported.xlsx
