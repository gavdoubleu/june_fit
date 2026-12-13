#!/bin/bash
# Usage: run.sh <run_id> <seed> <config_dir_name>
set -u
run_id=$1; seed=$2; config_name=${3:-config_plague_full_smoke}
runs_dir=/home/gavin/Documents/June_plus_plus/june_fit/data/plague_full_smoke
mkdir -p "$runs_dir/$run_id/rats"
cd /home/gavin/Documents/June_plus_plus/JUNE2-sticky
/usr/bin/time -v -o "$runs_dir/$run_id.time" ./build-sim/disease_sim \
  --world /home/gavin/Documents/MAY2/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5 \
  --config configs/$config_name/simulation.yaml \
  --runs-dir "$runs_dir" --run-id "$run_id" --seed "$seed" > "$runs_dir/$run_id.log" 2>&1
echo "exit $?" >> "$runs_dir/$run_id.log"
