#!/bin/bash

source ../../wholebif_rdb_profile.sh

python export_wholebif_to_xlsx.py \
    --template ./xlsx/WholeBIF.xlsx \
    --output   ./xlsx/WholeBIF_RDB_exported.xlsx
