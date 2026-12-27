#!/bin/bash
#SBATCH --job-name=eddy-detection
#SBATCH --partition=cpu
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=64G
#SBATCH --time=2-00:00:00
#SBATCH --output=%x_%j.out
#
# Eddy detection on GIGATL with Slurm (Datarmor), one job for the whole period.
# Submit from the folder where results must be written (VARIABLE/RUN/ is
# created there, relative input paths of the settings start from it):
#
#   sbatch run_detection_gigatl.slurm SIMUL VARIABLE RUN [options of detection_SIMUL.py]
#
#   sbatch run_detection_gigatl.slurm gigatl3 ow run0 --start 2007-03-25 --stop 2007-05-01
#   sbatch --time=7-00:00:00 run_detection_gigatl.slurm gigatl6 ow run00
#
# Options of detection_SIMUL.py: --start, --stop, --s-rho, --subdomain, --full-domain
# For long periods, prefer run_detection_gigatl_array.slurm (parallel parts):
# a GIGATL3 'ow' detection on the full domain takes ~8 min and 20 GB (more than
# 32 GB for some dates), ~350 in 2 days. Dates already done are skipped.
# Memory: check what a first job used with  sacct -j JOBID --format=JobID,MaxRSS,Elapsed
#
# The conda environment (python >= 3.10) is created once, see README.md

CONDA_ENV=${CONDA_ENV:-eddy-track-2027}
# Folder of detection_*.py and gigatl_detection.py (Slurm runs a copy of this
# script, so it can't be found from it)
SCRIPTS=${SCRIPTS:-$SLURM_SUBMIT_DIR}

if [ $# -lt 3 ]; then
    echo "usage: sbatch run_detection_gigatl.slurm SIMUL VARIABLE RUN [options]" >&2
    exit 1
fi
SIMUL=$1
VARIABLE=$2
RUN=$3
shift 3

cd "$SLURM_SUBMIT_DIR"

# A batch job doesn't read ~/.bashrc: set up Environment Modules if needed
if ! type module >/dev/null 2>&1; then
    source /usr/share/Modules/init/bash
fi
module load conda || exit 1
conda activate "$CONDA_ENV" || exit 1

echo "Job $SLURM_JOB_ID on $(hostname): $SIMUL $VARIABLE $RUN $*"
python -u "$SCRIPTS/detection_$SIMUL.py" "$VARIABLE" "$RUN" "$@"
