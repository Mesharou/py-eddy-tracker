# Eddy detection on GIGATL outputs (Datarmor)

- `gigatl_detection.py`: shared code (CROCO grid, time loop, outputs)
- `detection_gigatl1.py`, `detection_gigatl3.py`, `detection_gigatl6.py`: settings of each simulation
- `run_detection_gigatl.slurm`: one Slurm job for a period
- `run_detection_gigatl_array.slurm`: Slurm job array, the period is split between the tasks
- `run_network_gigatl.slurm`: networks of merging and splitting eddies
- `add_ts_gigatl.py`, `run_add_ts_gigatl.slurm`: temperature and salinity along tracks
- `run_detection_gigatl.pbs`: same for the former PBS Datarmor

```
python detection_gigatl3.py --help
```

## Conda environment (once)

On the Slurm Datarmor, conda is given by a module. Use conda-forge only (Anaconda
channels are blocked at Ifremer, remove `defaults` from your channels with
`conda config --remove channels defaults` if needed) and don't run `conda init`.

Dependencies come from conda-forge. Python must be 3.11: matplotlib must be < 3.8
(contours are no longer split by level since 3.8) and conda-forge has no build
of matplotlib 3.7 for python 3.12. These builds also keep numpy < 2.

```
module load conda
conda create --name eddy-track-2027 -c conda-forge --override-channels \
    python=3.11 "matplotlib<3.8" numpy numba scipy netcdf4 opencv pint pyyaml requests "zarr<3" pytest pip
conda activate eddy-track-2027

git clone -b dev_ow_2027 https://github.com/Mesharou/py-eddy-tracker.git
cd py-eddy-tracker
pip install polygon3          # not on conda-forge, built from source
pip install --no-deps -e .    # dependencies already given by conda
```

- `--no-deps` avoids a second OpenCV from pip (`opencv-python`) next to conda's
  `opencv`; `-e` makes a `git pull` enough to update the code.
- If `polygon3` fails to build, install a compiler first:
  `conda install -c conda-forge compilers`.
- If `git` or `pip` can't reach internet, try `module load noproxy` first.

Check:

```
python -c "import py_eddy_tracker, matplotlib, numpy; print(py_eddy_tracker.__version__, matplotlib.__version__, numpy.__version__)"
python -m pytest -q tests
```

The environment is in `~/conda-env/eddy-track-2027`. Another name can be given at
submission with `sbatch --export=ALL,CONDA_ENV=myenv ...`.

## Run

Inputs are read from `/scale/project/megatl/` (GIGATL3 isopycnals in
`/scale/project/megatl/EDDY/gigatl3/iso2/`), set at the top of each
`detection_gigatl*.py`. GIGATL6 still uses paths relative to the run folder
(`./iso`, `./HIS`): add links there, or set its paths.

Copy the scripts in the folder where results must be written, then submit from
this folder:

```
cp py-eddy-tracker/examples/datarmor/*.py py-eddy-tracker/examples/datarmor/*.slurm \
   py-eddy-tracker/examples/datarmor/tracking_gigatl.yaml .

# one job, one month
sbatch run_detection_gigatl.slurm gigatl3 ow run0 --start 2007-03-25 --stop 2007-04-25

# whole default period (GIGATL3: full domain, 2006-01-01 to 2013-07-30) in
# 48 parts, 16 at a time
sbatch run_detection_gigatl_array.slurm gigatl3 ow run0

# meddies subdomain only
sbatch run_detection_gigatl_array.slurm gigatl3 ow med0 --subdomain 1600 2600 2000 2800

squeue --me
```

Results are in `VARIABLE/RUN/` (`ow/run0/` here), Slurm logs in the submission
folder (`eddy-detection_JOBID.out`, `eddy-detection_ARRAYID_PART.out`).

A GIGATL3 `ow` detection on the full domain takes about 8 minutes and 20 GB.
Memory and time limits are a first guess: check a first job with
`sacct -j JOBID --format=JobID,MaxRSS,Elapsed` and adapt them with
`sbatch --mem=... --time=...`.

## Tracking

Once the detection is complete, track anticyclones and cyclones (one array
task each) from the same folder, with the settings of the 2023 GIGATL3
tracking (`tracking_gigatl.yaml`: AreaTracker, up to 1 day of virtual
observations, tracks of at least 21 days):

```
sbatch run_tracking_gigatl.slurm ow/run0 gigatl3_1h_ow_27.6
```

The second argument is the part of the detection file names between the
polarity and the date (`Anticyclonic_gigatl3_1h_ow_27.6_2007032500.nc`).
Results go to `tracking/run0/gigatl3_1h_ow_27.6/T21d_V1d/`: `Anticyclonic.nc`
(tracks of at least 21 days), `Anticyclonic_track_too_short.nc`,
`Anticyclonic_untracked.nc`, `Anticyclonic_correspondances.nc`, the same for
cyclones, and the configuration used.

Tracking needs a detection at every time step: the job first lists missing
detections and stops if there are any. Durations are counted in detections
(12 h each for GIGATL3 `ow`), e.g. for 30-day tracks:
`sbatch --export=ALL,TRACK_DURATION_MIN=60 run_tracking_gigatl.slurm ...`

## Temperature and salinity along tracks

Once the tracking is done, from the same folder (it needs `add_ts_gigatl.py`,
`detection_gigatl3.py` and `gigatl_detection.py`):

```
sbatch run_add_ts_gigatl.slurm gigatl3 tracking/run0/gigatl3_1h_ow_27.6/T21d_V1d
```

Values are read in the isopycnal files of the detection, on the same isopycnal,
and written in copies of the track files, in the `with_TS/` folder of the
tracks:

- `temp`, `salt`: at the center of the eddy, the extremum of `ow`
  (`longitude_max`, `latitude_max`), by bilinear interpolation
- `temp_mean`, `salt_mean`: averages of the grid points inside the contour,
  missing for detections added by the tracking between two real ones
  (`observation_flag` = 1, 8 % in the 2023 tracks), which have no contour

Only one of them: `--method center` or `--method contour` at the end of the
command. The contour is the one of maximal mean speed, `--contour effective`
takes the outermost one. To try a few days first:

```
sbatch run_add_ts_gigatl.slurm gigatl3 tracking/run0/gigatl3_1h_ow_27.6/T21d_V1d \
    --start 2007-03-25 --stop 2007-03-30 --save-dir test_TS
```

Isopycnal files have a few unrealistic values: temperatures out of [-3, 30] and
salinities out of [30, 42] are left out. py-eddy-tracker can't load a whole file
with `temp` and `salt`, which it doesn't know: use the original track files with
it, and the ones of `with_TS/` with netCDF4 or xarray.

## Networks (mergers and splits)

Networks are built from the detections, tracking isn't needed. Submit from the
same folder, with the same arguments as for tracking (one array task for each
polarity):

```
sbatch run_network_gigatl.slurm ow/run0 gigatl3_1h_ow_27.6
```

The settings are the ones of the previous GIGATL3 networks: a window of 10
detections (5 days) and an overlap of at least 20 %, in both steps. Results go
to `network/run0/gigatl3_1h_ow_27.6/window_10_10/`:

- `Anticyclonic_network_group.nc`: detections grouped by network (step 1,
  `EddyNetworkGroup`)
- `Anticyclonic_network.nc`: networks cut in segments, with `segment`,
  `next_obs` and `previous_obs` (step 2, `EddyNetworkBuildPath`)

and the same for cyclones. `track` is the network number, 0 for detections
without any link. For other settings:
`sbatch --export=ALL,WINDOW_GROUP=10,WINDOW_PATH=20,MIN_OVERLAP=0.2 run_network_gigatl.slurm ...`

Like tracking, the job stops if detections are missing. It also stops on
detections of the 2023 version, where time isn't packed (dates would be cut to
whole days): add `--export=ALL,GROUP_OPTIONS=--unraw` for them.

Memory is about 1.9 GB per million detections: ~115 GB for each polarity on the
full GIGATL3 domain, less on a subdomain (e.g. `sbatch --mem=64G ...`).

To keep only networks lasting at least 21 days (duration of the whole network,
not of each eddy), give the duration in seconds: `EddyNetworkSubSetter` reads
packed times, although its help says days.

```
EddyNetworkSubSetter Anticyclonic_network.nc Anticyclonic_network_21d.nc --length $((21 * 86400)) -1
```

Detections without any link (`track` 0) are kept in this file, even with
`--remove_trash`, which has no effect in this version: ignore `track == 0`.
