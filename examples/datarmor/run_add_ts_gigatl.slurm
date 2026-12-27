#!/bin/bash
#SBATCH --job-name=eddy-ts
#SBATCH --partition=cpu
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=64G
#SBATCH --time=06:00:00
#SBATCH --array=0-1
#SBATCH --output=%x_%A_%a.out
#
# Temperature and salinity along GIGATL eddy tracks with Slurm (Datarmor), read
# on the isopycnal of the detection (add_ts_gigatl.py).
# Array task 0 is for anticyclones, task 1 for cyclones, in parallel.
# Submit from the folder where detection_SIMUL.py was run, after the tracking:
#
#   sbatch run_add_ts_gigatl.slurm SIMUL TRACKS [options of add_ts_gigatl.py]
#
#   sbatch run_add_ts_gigatl.slurm gigatl3 tracking/run0/gigatl3_1h_ow_27.6/T21d_V1d
#     reads Anticyclonic.nc (and Cyclonic.nc) in this folder, and writes copies
#     with temperature and salinity in its with_TS/ folder
#
# Options of add_ts_gigatl.py:
#   --method center   value at the center of the eddy: temp, salt
#   --method contour  average inside the contour: temp_mean, salt_mean
#   --method both     the 4 variables (default)
#   --contour speed (default) or effective (outermost contour), for the average
#   --start, --stop, --isopycnal, --save-dir
# Try a few days first, e.g. --start 2007-03-25 --stop 2007-03-30 --save-dir test_TS
# Only cyclones:  sbatch --array=1 ...
#
# Resources: ~9.5 million detections took 4 s for one isopycnal file and 4 GB on a
# laptop (one process), plus the copy of the track file. The period of GIGATL3
# has ~550 files. Check what a first job used with
#   sacct -j JOBID --format=JobID,MaxRSS,Elapsed
#
# The conda environment (python >= 3.10) is created once, see README.md

CONDA_ENV=${CONDA_ENV:-eddy-track-2027}
# Folder of add_ts_gigatl.py, detection_*.py and gigatl_detection.py (Slurm runs
# a copy of this script, so it can't be found from it)
SCRIPTS=${SCRIPTS:-$SLURM_SUBMIT_DIR}

if [ $# -lt 2 ]; then
    echo "usage: sbatch run_add_ts_gigatl.slurm SIMUL TRACKS [options]" >&2
    exit 1
fi
SIMUL=$1
TRACKS=${2%/}
shift 2
POLARITIES=(Anticyclonic Cyclonic)
POLARITY=${POLARITIES[${SLURM_ARRAY_TASK_ID:-0}]}

cd "$SLURM_SUBMIT_DIR"

# A batch job doesn't read ~/.bashrc: set up Environment Modules if needed
if ! type module >/dev/null 2>&1; then
    source /usr/share/Modules/init/bash
fi
module load conda || exit 1
conda activate "$CONDA_ENV" || exit 1

echo "Job $SLURM_JOB_ID on $(hostname): $SIMUL $TRACKS $POLARITY $*"
python -u "$SCRIPTS/add_ts_gigatl.py" "$SIMUL" "$TRACKS" --polarity "$POLARITY" \
    --nproc "${SLURM_CPUS_PER_TASK:-1}" "$@"
