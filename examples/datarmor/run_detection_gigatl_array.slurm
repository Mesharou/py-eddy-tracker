#!/bin/bash
#SBATCH --job-name=eddy-detection
#SBATCH --partition=cpu
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=64G
#SBATCH --time=1-00:00:00
#SBATCH --array=0-47%16
#SBATCH --output=%x_%A_%a.out
#
# Eddy detection on GIGATL with a Slurm job array (Datarmor): the period is
# split in as many parts as tasks in the array, each task detects one part.
# Submit from the folder where results must be written (VARIABLE/RUN/ is
# created there, relative input paths of the settings start from it):
#
#   sbatch run_detection_gigatl_array.slurm SIMUL VARIABLE RUN [options of detection_SIMUL.py]
#
#   sbatch run_detection_gigatl_array.slurm gigatl3 ow run0
#   sbatch --array=0-31%10 run_detection_gigatl_array.slurm gigatl3 ow iso10 --s-rho 10
#
# The array index is the part (indexes must start at 0), the number of parts is
# the last index + 1, or NPARTS if given, e.g. to rerun parts 3 and 7 of 48
# (dates already done are skipped, so a stopped part goes on where it stopped):
#
#   sbatch --array=3,7 --export=ALL,NPARTS=48 run_detection_gigatl_array.slurm gigatl3 ow run0
#
# Default: 48 parts, 16 at a time. For GIGATL3 'ow' on the full domain (5536
# detections, ~8 min and 20 GB each, more than 32 GB for some dates), a part is
# ~115 detections, ~15h.
#
# Memory: check what a first job used with  sacct -j JOBID --format=JobID,MaxRSS,Elapsed
# The conda environment (python >= 3.10) is created once, see README.md

CONDA_ENV=${CONDA_ENV:-eddy-track-2027}
# Folder of detection_*.py and gigatl_detection.py (Slurm runs a copy of this
# script, so it can't be found from it)
SCRIPTS=${SCRIPTS:-$SLURM_SUBMIT_DIR}

if [ $# -lt 3 ]; then
    echo "usage: sbatch run_detection_gigatl_array.slurm SIMUL VARIABLE RUN [options]" >&2
    exit 1
fi
SIMUL=$1
VARIABLE=$2
RUN=$3
shift 3

PART=$SLURM_ARRAY_TASK_ID
NPARTS=${NPARTS:-$((SLURM_ARRAY_TASK_MAX + 1))}

cd "$SLURM_SUBMIT_DIR"

# A batch job doesn't read ~/.bashrc: set up Environment Modules if needed
if ! type module >/dev/null 2>&1; then
    source /usr/share/Modules/init/bash
fi
module load conda || exit 1
conda activate "$CONDA_ENV" || exit 1

echo "Job ${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID} on $(hostname): $SIMUL $VARIABLE $RUN $* (part $PART of $NPARTS)"
python -u "$SCRIPTS/detection_$SIMUL.py" "$VARIABLE" "$RUN" "$@" --nparts $NPARTS --part $PART
