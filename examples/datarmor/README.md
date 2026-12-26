# Eddy detection on GIGATL outputs (Datarmor)

- `gigatl_detection.py`: shared code (CROCO grid, time loop, outputs)
- `detection_gigatl1.py`, `detection_gigatl3.py`, `detection_gigatl6.py`: settings of each simulation
- `run_detection_gigatl.slurm`: one Slurm job for a period
- `run_detection_gigatl_array.slurm`: Slurm job array, the period is split between the tasks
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
conda create --name eddy-track -c conda-forge --override-channels \
    python=3.11 "matplotlib<3.8" numpy numba scipy netcdf4 opencv pint pyyaml requests "zarr<3" pytest pip
conda activate eddy-track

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

The environment is in `~/conda-env/eddy-track`. Another name can be given at
submission with `sbatch --export=ALL,CONDA_ENV=myenv ...`.

## Run

Inputs are read from `/scale/project/megatl/` (GIGATL3 isopycnals in
`/scale/project/megatl/EDDY/gigatl3/iso2/`), set at the top of each
`detection_gigatl*.py`. GIGATL6 still uses paths relative to the run folder
(`./iso`, `./HIS`): add links there, or set its paths.

Copy the scripts in the folder where results must be written, then submit from
this folder:

```
cp py-eddy-tracker/examples/datarmor/*.py py-eddy-tracker/examples/datarmor/*.slurm .

# one job
sbatch run_detection_gigatl.slurm gigatl3 ow med0 --start 2007-03-25 --stop 2007-10-01

# whole default period in 16 parts, 8 at a time
sbatch run_detection_gigatl_array.slurm gigatl3 ow med0

squeue --me
```

Results are in `VARIABLE/RUN/` (`ow/med0/` here), Slurm logs in the submission
folder (`eddy-detection_JOBID.out`, `eddy-detection_ARRAYID_PART.out`).

Memory (64G) and time limits are a first guess: check a first job with
`sacct -j JOBID --format=JobID,MaxRSS,Elapsed` and adapt them with
`sbatch --mem=... --time=...`.
