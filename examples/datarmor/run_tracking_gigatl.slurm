#!/bin/bash
#SBATCH --job-name=eddy-tracking
#SBATCH --partition=cpu
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=128G
#SBATCH --time=7-00:00:00
#SBATCH --array=0-1
#SBATCH --output=%x_%A_%a.out
#
# Eddy tracking of GIGATL detections with Slurm (Datarmor), with the settings
# of the 2023 GIGATL3 tracking (tracking_gigatl.yaml: AreaTracker, 1 day of
# virtual observations, tracks of at least 21 days).
# Array task 0 tracks anticyclones, task 1 cyclones, in parallel.
# Submit from the folder where detection_SIMUL.py was run:
#
#   sbatch run_tracking_gigatl.slurm DETECTIONS LABEL [SAVE_DIR]
#
#   sbatch run_tracking_gigatl.slurm ow/run0 gigatl3_1h_ow_27.6
#     tracks ow/run0/Anticyclonic_gigatl3_1h_ow_27.6_*.nc (and Cyclonic_...)
#     into tracking/run0/gigatl3_1h_ow_27.6/T21d_V1d/
#
# LABEL is the part of the detection file names between the polarity and the
# date. Other durations, in number of detections (12 h each for GIGATL3 ow):
#   sbatch --export=ALL,VIRTUAL_LENGTH_MAX=2,TRACK_DURATION_MIN=60 ...
# Smallest overlap of two successive outer contours (intersection / union), 0.2 by default:
#   sbatch --export=ALL,VIRTUAL_LENGTH_MAX=4,CMIN=0.1 ...
# Only cyclones:  sbatch --array=1 ...
# Memory and time are a guess for the full GIGATL3 domain over 7.5 years
# (~60 million detections per polarity): check what a first job used with  sacct -j JOBID --format=JobID,MaxRSS,Elapsed
#
# The conda environment (python >= 3.10) is created once, see README.md

CONDA_ENV=${CONDA_ENV:-eddy-track-2027}
SCRIPTS=${SCRIPTS:-$SLURM_SUBMIT_DIR}
VIRTUAL_LENGTH_MAX=${VIRTUAL_LENGTH_MAX:-2}
TRACK_DURATION_MIN=${TRACK_DURATION_MIN:-42}
CMIN=${CMIN:-0.2}

if [ $# -lt 2 ]; then
    echo "usage: sbatch run_tracking_gigatl.slurm DETECTIONS LABEL [SAVE_DIR]" >&2
    exit 1
fi
DETECTIONS=${1%/}
LABEL=$2
NAME="T$((TRACK_DURATION_MIN / 2))d_V$((VIRTUAL_LENGTH_MAX / 2))d"
[ "$CMIN" = 0.2 ] || NAME="${NAME}_cmin$CMIN"
SAVE_DIR=${3:-tracking/$(basename "$DETECTIONS")/$LABEL/$NAME}
POLARITIES=(Anticyclonic Cyclonic)
POLARITY=${POLARITIES[${SLURM_ARRAY_TASK_ID:-0}]}

cd "$SLURM_SUBMIT_DIR"

# A batch job doesn't read ~/.bashrc: set up Environment Modules if needed
if ! type module >/dev/null 2>&1; then
    source /usr/share/Modules/init/bash
fi
module load conda || exit 1
conda activate "$CONDA_ENV" || exit 1

PATTERN="$DETECTIONS/${POLARITY}_${LABEL}_*.nc"
echo "Job $SLURM_JOB_ID on $(hostname): $PATTERN -> $SAVE_DIR"
echo "VIRTUAL_LENGTH_MAX=$VIRTUAL_LENGTH_MAX TRACK_DURATION_MIN=$TRACK_DURATION_MIN CMIN=$CMIN"

# Tracking needs one file every time step: report missing detections first
python - "$PATTERN" <<'EOF' || exit 1
import glob, re, sys
from datetime import datetime
files = sorted(glob.glob(sys.argv[1]))
dates = sorted(datetime.strptime(re.search(r"_(\d{10})\.nc$", f).group(1), "%Y%m%d%H") for f in files)
if len(dates) < 2:
    sys.exit(f"{len(dates)} detection file(s) match {sys.argv[1]}")
steps = sorted({b - a for a, b in zip(dates, dates[1:])})
print(f"{len(dates)} detections from {dates[0]} to {dates[-1]}, step {steps[0]}")
gaps = [(a, b) for a, b in zip(dates, dates[1:]) if b - a != steps[0]]
if gaps:
    for a, b in gaps[:20]:
        print(f"  missing detections between {a} and {b}")
    sys.exit(f"{len(gaps)} gap(s): run the detection again for these dates")
EOF

mkdir -p "$SAVE_DIR" || exit 1
CONFIG="$SAVE_DIR/${POLARITY}_tracking.yaml"
sed -e "s|FILES_PATTERN: .*|FILES_PATTERN: $PATTERN|" \
    -e "s|SAVE_DIR: .*|SAVE_DIR: $SAVE_DIR|" \
    -e "s|^VIRTUAL_LENGTH_MAX: .*|VIRTUAL_LENGTH_MAX: $VIRTUAL_LENGTH_MAX|" \
    -e "s|^TRACK_DURATION_MIN: .*|TRACK_DURATION_MIN: $TRACK_DURATION_MIN|" \
    -e "s|^    cmin: .*|    cmin: $CMIN|" \
    "$SCRIPTS/tracking_gigatl.yaml" > "$CONFIG" || exit 1
grep -q "^    cmin: $CMIN\$" "$CONFIG" || { echo "no cmin in $SCRIPTS/tracking_gigatl.yaml: copy the new one" >&2; exit 1; }

EddyTracking "$CONFIG" -v INFO
