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
channels are blocked at Ifremer) and don't run `conda init`:

```
module load conda
conda create --name eddy-track -c conda-forge --override-channels python=3.12 pip
conda activate eddy-track
cd py-eddy-tracker
pip install .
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
