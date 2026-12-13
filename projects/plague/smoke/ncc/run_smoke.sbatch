#!/bin/bash
# One rat-coupled plague smoke run on NCC: render templates with smoke/ncc/fit.yaml, cut end_date, run.
# Usage (from this dir): sbatch [flags] run_smoke.sbatch <run_id> <seed> <end_date YYYY-MM-DD>
# Flags as run for issue 66: -p cpu -c 8 --mem 16G -t 01:00:00 (month 1); see README for the full window.
#SBATCH -J plague-smoke
#SBATCH -o %x-%j.out
set -euo pipefail
run_id=$1; seed=$2; end_date=$3
smoke_dir=$(pwd)
june_fit_bin=$HOME/Work/JUNE2/june_fit/june_fit/.venv/bin/june-fit
runs_root=$HOME/Work/plague_ncc_smoke
run_dir=$runs_root/$run_id

[ -e "$run_dir" ] && { echo "$run_dir exists" >&2; exit 1; }
"$june_fit_bin" render "$smoke_dir/fit.yaml" --out "$run_dir"
sed -i "s/^  end_date: .*/  end_date: \"$end_date\"/" "$run_dir/simulation.yaml"
sed -i "s/^  rng_seed: .*/  rng_seed: $seed/" "$run_dir/rats_plugin.yaml"
mkdir -p "$run_dir/rats"

disease_sim=$(sed -n 's/^  disease_sim: //p' "$smoke_dir/fit.yaml")
world=$(sed -n 's/^  world: //p' "$smoke_dir/fit.yaml")
export OMP_NUM_THREADS=${SLURM_CPUS_PER_TASK:-1}
echo "host $(hostname), OMP_NUM_THREADS $OMP_NUM_THREADS, start $(date -Is)"
set +e
/usr/bin/time -v -o "$run_dir/time.txt" "$disease_sim" --world "$world" --config "$run_dir/simulation.yaml" \
  --runs-dir "$run_dir" --run-id run --seed "$seed" > "$run_dir/sim.log" 2>&1
status=$?
echo "exit $status, end $(date -Is)"
du -sh "$run_dir"/run "$run_dir"/rats
exit $status
