#!/bin/bash
#SBATCH --job-name=eddy-network
#SBATCH --partition=cpu
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=2
#SBATCH --mem=160G
#SBATCH --time=3-00:00:00
#SBATCH --array=0-1
#SBATCH --output=%x_%A_%a.out
#
# Networks of merging and splitting eddies from GIGATL detections with Slurm
# (Datarmor), with the settings of the previous GIGATL3 networks
# (network/window_10_10: window of 10 detections and overlap of at least 20 %
# in both steps). It starts from the detections, tracking isn't needed.
#   1. EddyNetworkGroup: group the detections that overlap in time
#   2. EddyNetworkBuildPath: cut each group in segments, linked by their
#      mergers and splits
# Array task 0 is for anticyclones, task 1 for cyclones, in parallel.
# Submit from the folder where detection_SIMUL.py was run:
#
#   sbatch run_network_gigatl.slurm DETECTIONS LABEL [SAVE_DIR]
#
#   sbatch run_network_gigatl.slurm ow/run0 gigatl3_1h_ow_27.6
#     reads ow/run0/Anticyclonic_gigatl3_1h_ow_27.6_*.nc (and Cyclonic_...),
#     writes Anticyclonic_network_group.nc (step 1) and Anticyclonic_network.nc
#     (step 2) in network/run0/gigatl3_1h_ow_27.6/window_10_10/
#
# LABEL is the part of the detection file names between the polarity and the
# date. Windows are in number of detections (12 h each for GIGATL3 ow, so 10 is
# 5 days), one for each step:
#   sbatch --export=ALL,WINDOW_GROUP=10,WINDOW_PATH=20,MIN_OVERLAP=0.2 ...
# Only cyclones:  sbatch --array=1 ...
# Memory: about 1.9 GB per million detections (measured on 3 months of the 2023
# GIGATL3 detections), so ~115 GB for the full GIGATL3 domain over 7.5 years
# (~60 million detections per polarity), expected to take less than a day. Check
# what a first job used with  sacct -j JOBID --format=JobID,MaxRSS,Elapsed
#
# The conda environment (python >= 3.10) is created once, see README.md

CONDA_ENV=${CONDA_ENV:-eddy-track-2027}
WINDOW_GROUP=${WINDOW_GROUP:-10}
WINDOW_PATH=${WINDOW_PATH:-10}
MIN_OVERLAP=${MIN_OVERLAP:-0.2}
# Other options of EddyNetworkGroup, e.g. --unraw
GROUP_OPTIONS=${GROUP_OPTIONS:-}

if [ $# -lt 2 ]; then
    echo "usage: sbatch run_network_gigatl.slurm DETECTIONS LABEL [SAVE_DIR]" >&2
    exit 1
fi
DETECTIONS=${1%/}
LABEL=$2
SAVE_DIR=${3:-network/$(basename "$DETECTIONS")/$LABEL/window_${WINDOW_GROUP}_${WINDOW_PATH}}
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
echo "WINDOW_GROUP=$WINDOW_GROUP WINDOW_PATH=$WINDOW_PATH MIN_OVERLAP=$MIN_OVERLAP GROUP_OPTIONS=$GROUP_OPTIONS"

# The window of step 1 is a number of files: report missing detections first.
# Check also how time is stored: step 1 copies packed values, and would cut
# dates to whole days in files where time is in days (not packed)
python - "$PATTERN" "$GROUP_OPTIONS" <<'EOF' || exit 1
import glob, re, sys
from datetime import datetime
from netCDF4 import Dataset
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
if "--unraw" not in sys.argv[2].split():
    for f in (files[0], files[-1]):
        with Dataset(f) as nc:
            if "scale_factor" not in nc.variables["time"].ncattrs():
                sys.exit(f"time isn't packed in {f} (other version of py-eddy-tracker): "
                         "submit with --export=ALL,GROUP_OPTIONS=--unraw")
EOF

mkdir -p "$SAVE_DIR" || exit 1
GROUP="$SAVE_DIR/${POLARITY}_network_group.nc"
NETWORK="$SAVE_DIR/${POLARITY}_network.nc"

# The pattern must stay quoted: it is expanded by EddyNetworkGroup
echo "$(date) step 1: $GROUP"
EddyNetworkGroup "$PATTERN" "$GROUP" --window "$WINDOW_GROUP" \
    --min-overlap "$MIN_OVERLAP" $GROUP_OPTIONS -v INFO || exit 1

echo "$(date) step 2: $NETWORK"
EddyNetworkBuildPath "$GROUP" "$NETWORK" --window "$WINDOW_PATH" \
    --min-overlap "$MIN_OVERLAP" -v INFO || exit 1

echo "$(date) done"
