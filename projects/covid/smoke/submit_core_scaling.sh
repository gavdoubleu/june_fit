#!/bin/bash
# Core-scaling smoke runs of ../templates on the gb_2020 world: one SLURM job per rank count, the full
# 2020-02-01 -> 2020-07-31 window, to measure wall time per simulated day and memory against core count.
# Jobs share nodes (no --exclusive) so they start sooner; each asks for $MEM (default 240G, nearly all of a 250G node) as memory for
# 65M people is untested (sacct MaxRSS after the run gives the real figure). Neighbours may add some noise to
# the timing. The 24 h limit helps backfill; every output line is prefixed with wall-clock time, so the "Day N" lines give the
# per-day pace even for a run cut off by the time limit.
# Infectiousness (the median of max_infectiousness, 1 in the templates, where R0 is about 6.7) is set to
# $INFECTIOUSNESS (default 0.45, R0 about 3) so the per-day cost resembles a plausible Trial's.
# 128G was too little: n24 and n32 were OOM-killed while loading the world.
# Usage: [INFECTIOUSNESS=x] [MEM=y] ./submit_core_scaling.sh [ranks ...]   (default 4 8 16 24 32)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
TEMPLATES=$HERE/../templates
ROOT=/nobackup/klcn31/covid_fit/smoke_core_scaling
WORLD=/nobackup/klcn31/covid_fit/gb_2020/world_state_gb_2020.h5
DISEASE_SIM=/home/klcn31/Work/JUNE/JUNE2/build/disease_sim
MPIEXEC=/nobackup/klcn31/micromamba/envs/june2/bin/mpiexec
DECOMP=/home/klcn31/Work/JUNE/JUNE2/data/domain_decomposition/2021
PYTHON=/home/klcn31/Work/june_fit/.venv/bin/python
SEED=2020
INFECTIOUSNESS=${INFECTIOUSNESS:-0.45}
MEM=${MEM:-240G}
[ $# -eq 0 ] && set -- 4 8 16 24 32
RANKS=("$@")

for n in "${RANKS[@]}"; do
  dir=$ROOT/n$(printf '%02d' "$n")
  if [ -e "$dir" ]; then echo "exists, skipping: $dir" >&2; continue; fi
  mkdir -p "$dir/config"
  # Render as the fitter does: Jinja2, StrictUndefined, *.yaml only; other files copied
  "$PYTHON" - "$TEMPLATES" "$dir/config" "$DECOMP" "$INFECTIOUSNESS" <<'EOF'
import sys, shutil, pathlib, jinja2
src, dst, decomp = map(pathlib.Path, sys.argv[1:4])
infectiousness = sys.argv[4]
env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True, autoescape=False)
for p in sorted(src.iterdir()):
    if p.suffix == ".yaml":
        (dst / p.name).write_text(env.from_string(p.read_text()).render(config_dir=str(dst), domain_decomposition_dir=str(decomp)))
    else:
        shutil.copy2(p, dst / p.name)
d = dst / "disease.yaml"
old = "max_infectiousness:\n      type: lognormal\n      s: 0.5  \n      loc: 0.0\n      scale: 1\n"
text = d.read_text()
assert text.count(old) == 1, "max_infectiousness block not found in disease.yaml"
d.write_text(text.replace(old, old.replace("scale: 1\n", f"scale: {infectiousness}  # smoke Infectiousness\n")))
EOF
  cat > "$dir/job.sh" <<EOF
#!/bin/bash
#SBATCH --job-name=covid_smoke_n$n
#SBATCH --partition=shared
#SBATCH --nodes=1
#SBATCH --ntasks=$n
#SBATCH --cpus-per-task=1
#SBATCH --mem=$MEM
#SBATCH --time=1-00:00:00
#SBATCH --output=$dir/job.out
cd $dir
echo "start \$(date -Is) on \$(hostname), $n ranks"
OMP_NUM_THREADS=1 $MPIEXEC -n $n $DISEASE_SIM --world $WORLD --config $dir/config/simulation.yaml \\
  --runs-dir $dir --run-id run --seed $SEED 2>&1 | awk '{ print strftime("%Y-%m-%dT%H:%M:%S"), \$0; fflush() }'
rc=\${PIPESTATUS[0]}
echo "end \$(date -Is) exit \$rc"
exit \$rc
EOF
  sbatch --parsable "$dir/job.sh" | sed "s/^/n$n job /"
done
