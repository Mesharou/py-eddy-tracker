"""
Eddy detection on GIGATL (CROCO) outputs, shared by detection_gigatl*.py

Each detection_gigatlN.py script only defines a CONFIG dictionary describing the
simulation (where files are, how time is split between files, grid size...) and
calls main(CONFIG). Usage, from the folder where outputs must be written:

    python detection_gigatl6.py VARNAME RUN [--start YYYY-MM-DD] [--stop YYYY-MM-DD]
        [--isopycnal VALUE | --s-rho INDEX] [--subdomain X1 X2 Y1 Y2 | --full-domain]
        [--nparts N --part K] [--overwrite]

Dates whose two detection files already exist are skipped, so a stopped job can
be submitted again: --overwrite runs them again.

--nparts/--part split the period in N parts of (nearly) the same number of
detections and run only part K (0 <= K < N), to share it between the tasks of
a job array.

VARNAME is 'zeta' (sea surface height) or 'ow' (Okubo-Weiss on an isopycnal, the
relative vorticity 'vrt' must be in the same file). Results are written in
VARNAME/RUN/.

CONFIG keys:

- name: label used in output filenames
- file_period, record_period: timedelta covering one file, and between 2 records
- detection_period: timedelta between 2 detections (multiple of record_period)
- origin: datetime of the first record of a file (files are aligned on it)
- start, stop: default period of detection (datetime, stop excluded)
- varnames: dict, for each VARNAME accepted, a dict with
    - filename(file_start, file_counter): function returning the file to read,
      file_counter is the record number (from origin) of the first record of the file
    - gridname: file with coordinates (None: same as filename)
    - lon, lat: names of coordinates
    - isopycnal: density of the isopycnal to read, its index is found in the
      vertical coordinate level_name ("isopycnal" by default) of each file read
    - s_rho: vertical index to read when isopycnal isn't given (-1 at surface)
    - level: optional, vertical level value used to label outputs (e.g. 0 at surface)
    - level_file, level_name: optional, file/variable giving the vertical level
      value of s_rho to label outputs, when neither isopycnal nor level is given
      (otherwise s_rho is used)
    - detection: keyword arguments for eddy_identification
    - any key of the simulation level below (origin, file_period, record_period,
      detection_period, start, stop, subdomain, xlim, ylim), to override it for
      this VARNAME (e.g. surface and isopycnal files split differently in time)
- subdomain: None for the full domain, or (x1, x2, y1, y2) in rho points
- xlim, ylim: limits of the quick-look figure (None: automatic)
"""

import argparse
from datetime import datetime
from functools import lru_cache
import os
import shutil
import sys

import matplotlib

matplotlib.use("Agg")  # batch jobs: no display
from matplotlib import pyplot as plt  # noqa: E402
from netCDF4 import Dataset  # noqa: E402
from numpy import abs as np_abs, asarray, zeros  # noqa: E402

from py_eddy_tracker import start_logger  # noqa: E402
from py_eddy_tracker.dataset.grid import UnRegularGridDataset  # noqa: E402


class RomsDataset(UnRegularGridDataset):
    """CROCO/ROMS grid: u and v are on staggered grids, vorticity on psi points"""

    __slots__ = list()

    def init_speed_coef(self, uname, vname):
        # xi_u and eta_v must be specified because these dimensions are not used in lon/lat
        u = self.grid(uname, indexs=self.indexs)
        v = self.grid(vname, indexs=self.indexs)
        u = self.rho_2d(u.T).T
        v = self.rho_2d(v)
        self._speed_norm = (v**2 + u**2) ** 0.5

    @staticmethod
    def rho_2d(x):
        """Transformation to have u or v on same grid than h"""
        M, Lp = x.shape
        new_x = zeros((M + 1, Lp))
        new_x[1:-1] = 0.5 * (x[:-1] + x[1:])
        new_x[0] = new_x[1]
        new_x[-1] = new_x[-2]
        return new_x

    @staticmethod
    def psi2rho(var_psi):
        """Transformation to have vrt on same grid than h (used for 'ow')"""
        M, L = var_psi.shape
        Mp, Lp = M + 1, L + 1
        Mm, Lm = M - 1, L - 1
        var_rho = zeros((Mp, Lp))
        var_rho[1:M, 1:L] = 0.25 * (
            var_psi[0:Mm, 0:Lm]
            + var_psi[0:Mm, 1:L]
            + var_psi[1:M, 0:Lm]
            + var_psi[1:M, 1:L]
        )
        var_rho[0, :] = var_rho[1, :]
        var_rho[Mp - 1, :] = var_rho[M - 1, :]
        var_rho[:, 0] = var_rho[:, 1]
        var_rho[:, Lp - 1] = var_rho[:, L - 1]
        return var_rho


def indexs_for(record, s_rho, subdomain):
    """Indexes for CROCO dimension names (classic and XIOS outputs)"""
    if subdomain is None:
        sx = sy = sxu = syv = slice(None)
    else:
        x1, x2, y1, y2 = subdomain
        sx, sy = slice(x1, x2), slice(y1, y2)
        sxu, syv = slice(x1, x2 - 1), slice(y1, y2 - 1)
    return dict(
        time=record,
        time_counter=record,
        xi_rho=sx,
        eta_rho=sy,
        xi_u=sxu,
        eta_v=syv,
        x_rho=sx,
        y_rho=sy,
        x_u=sxu,
        y_u=sy,
        x_v=sx,
        y_v=syv,
        s_rho=s_rho,
    )


def locate(config, date):
    """Return start date, first record number of the file containing date, and record index in this file"""
    record = (date - config["origin"]) // config["record_period"]
    per_file = config["file_period"] // config["record_period"]
    file_counter = record - record % per_file
    file_start = config["origin"] + file_counter * config["record_period"]
    return file_start, file_counter, record % per_file


# Densities are float32 in the files: 27.8 is stored as 27.799999...
ISOPYCNAL_TOLERANCE = 1e-3


@lru_cache(maxsize=None)
def isopycnal_index(filename, level_name, isopycnal):
    """Vertical index of isopycnal in the vertical coordinate level_name of filename"""
    with Dataset(filename) as nc:
        if level_name not in nc.variables:
            raise ValueError(f"no vertical coordinate {level_name} in {filename}")
        values = asarray(nc.variables[level_name][:], dtype="f8")
    distance = np_abs(values - isopycnal)
    index = int(distance.argmin())
    if distance[index] > ISOPYCNAL_TOLERANCE:
        raise ValueError(
            f"isopycnal {isopycnal} not in {filename}, "
            f"{level_name} is: {', '.join(f'{v:g}' for v in values)}"
        )
    return index


def vertical_index(config, filename):
    if config.get("isopycnal") is None:
        return config["s_rho"]
    return isopycnal_index(
        filename, config.get("level_name", "isopycnal"), float(config["isopycnal"])
    )


def level_label(var_config, s_rho, filename):
    """Vertical level used in output names: isopycnal, level, value of s_rho in
    level_name (read in level_file or filename), or s_rho"""
    if var_config.get("isopycnal") is not None:
        level = round(float(var_config["isopycnal"]), 4)
    elif var_config.get("level") is not None:
        level = var_config["level"]
    else:
        level = s_rho
        level_name = var_config.get("level_name")
        level_file = var_config.get("level_file") or filename
        if level_name is not None:
            with Dataset(os.path.expanduser(level_file)) as nc:
                if level_name in nc.variables:
                    # 27.8 rather than 27.799999237060547 for a float32 value
                    level = round(float(nc.variables[level_name][s_rho]), 4)
    return f"{level:04}"


def check_subdomain(filename, lon_name, subdomain):
    if subdomain is None:
        return
    with Dataset(filename) as nc:
        ny, nx = nc.variables[lon_name].shape[-2:]
    x1, x2, y1, y2 = subdomain
    if not (0 <= x1 < x2 <= nx and 0 <= y1 < y2 <= ny):
        raise ValueError(
            f"subdomain {subdomain} (x1, x2, y1, y2) is outside the grid "
            f"of {filename}: x in [0, {nx}], y in [0, {ny}]"
        )


def save_figure(a, c, config, filename):
    fig = plt.figure(figsize=(15, 7))
    ax = fig.add_axes([0.03, 0.03, 0.94, 0.94])
    ax.set_title("Eddies detected -- Cyclonic(red) and Anticyclonic(blue)")
    if config.get("xlim") is not None:
        ax.set_xlim(*config["xlim"])
    if config.get("ylim") is not None:
        ax.set_ylim(*config["ylim"])
    ax.set_aspect("equal")
    a.display(ax, color="b", linewidth=0.5)
    c.display(ax, color="r", linewidth=0.5)
    ax.grid()
    fig.savefig(filename)
    # Must be closed, else memory grows at each time step
    plt.close(fig)


def settings_for(config, varname):
    """Simulation settings, overridden by the ones given for varname"""
    if varname not in config["varnames"]:
        raise ValueError(
            f"{varname} is not configured for {config['name']}, "
            f"available: {', '.join(config['varnames'])}"
        )
    settings = {k: v for k, v in config.items() if k != "varnames"}
    settings.update(config["varnames"][varname])
    return settings


def complete(filename):
    """True if filename is a detection file that can be read"""
    if not os.path.exists(filename):
        return False
    try:
        with Dataset(filename) as nc:
            return "time" in nc.variables
    except OSError:
        return False


def write_detection(eddies, filename):
    """Write in a temporary file renamed at the end, so that a job stopped while
    writing doesn't leave an incomplete file that would be taken as done"""
    tmp = filename + ".tmp"
    with Dataset(tmp, "w") as nc:
        eddies.to_netcdf(nc)
    os.replace(tmp, filename)


def detect(config, varname, run, start, stop, overwrite=False):
    """Detection from start to stop (excluded), config is given by settings_for.
    Dates whose two detection files already exist are skipped, unless overwrite"""
    if config["detection_period"] % config["record_period"]:
        raise ValueError("detection_period must be a multiple of record_period")

    # Case-specific folder, with a copy of the scripts used
    folder = os.path.join(varname, run)
    os.makedirs(folder, exist_ok=True)
    for script in (sys.argv[0], __file__):
        shutil.copy(script, folder)

    gridname = config.get("gridname")
    if gridname is not None:
        gridname = os.path.expanduser(gridname)

    date = start
    while date < stop:
        file_start, file_counter, record = locate(config, date)
        filename = os.path.expanduser(config["filename"](file_start, file_counter))
        print(f"{date:%Y-%m-%d %H:%M} : record {record} of {filename}", flush=True)
        s_rho = vertical_index(config, filename)
        if date == start:
            check_subdomain(
                gridname or filename, config["lon"], config.get("subdomain")
            )
            if config.get("isopycnal") is not None:
                print(f"isopycnal {config['isopycnal']} is s_rho={s_rho}", flush=True)
            label = (
                f"{config['name']}_{varname}_{level_label(config, s_rho, filename)}_"
            )

        out = os.path.join(folder, "{}_" + label + date.strftime("%Y%m%d%H") + ".nc")
        if not overwrite and all(
            complete(out.format(sign)) for sign in ("Anticyclonic", "Cyclonic")
        ):
            print("  already done, skipped", flush=True)
            date += config["detection_period"]
            continue

        h = RomsDataset(
            filename,
            config["lon"],
            config["lat"],
            gridname=gridname,
            indexs=indexs_for(record, s_rho, config.get("subdomain")),
        )
        a, c = h.eddy_identification(varname, "u", "v", date, **config["detection"])

        write_detection(a, out.format("Anticyclonic"))
        write_detection(c, out.format("Cyclonic"))
        save_figure(
            a,
            c,
            config,
            os.path.join(
                folder, "eddies_" + label + date.strftime("%Y%m%d%H") + ".png"
            ),
        )
        date += config["detection_period"]


def split_period(start, stop, period, nparts, part):
    """Part of [start, stop) with ~1/nparts of the detections, aligned on period"""
    nb = -(-(stop - start) // period)  # number of detections, rounded up
    per_part = -(-nb // nparts)
    first = start + part * per_part * period
    return first, min(stop, first + per_part * period)


def main(config):
    parser = argparse.ArgumentParser(description=f"Eddy detection on {config['name']}")
    parser.add_argument("varname", help=f"one of: {', '.join(config['varnames'])}")
    parser.add_argument("run", help="name of the run, results go in VARNAME/RUN/")
    parser.add_argument("--start", help="first date YYYY-MM-DD[THH]", default=None)
    parser.add_argument(
        "--stop", help="end date (excluded) YYYY-MM-DD[THH]", default=None
    )
    level = parser.add_mutually_exclusive_group()
    level.add_argument(
        "--isopycnal",
        type=float,
        help="density of the isopycnal to use (index read in the files)",
    )
    level.add_argument(
        "--s-rho", type=int, help="vertical index to use, instead of --isopycnal"
    )
    domain = parser.add_mutually_exclusive_group()
    domain.add_argument(
        "--subdomain",
        type=int,
        nargs=4,
        metavar=("X1", "X2", "Y1", "Y2"),
        help="subdomain in rho points",
    )
    domain.add_argument(
        "--full-domain", action="store_true", help="ignore configured subdomain"
    )
    parser.add_argument(
        "--nparts", type=int, default=1, help="split the period in NPARTS parts"
    )
    parser.add_argument(
        "--part", type=int, default=0, help="part to run, from 0 to NPARTS - 1"
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="run again the dates already done (skipped by default)",
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()
    if args.nparts < 1 or not 0 <= args.part < args.nparts:
        parser.error("--part must be in [0, NPARTS - 1] and NPARTS >= 1")

    start_logger().setLevel(args.log_level)
    settings = settings_for(config, args.varname)
    if args.isopycnal is not None:
        settings["isopycnal"] = args.isopycnal
    elif args.s_rho is not None:
        settings["s_rho"] = args.s_rho
        settings["isopycnal"] = None
    if args.subdomain is not None:
        settings["subdomain"] = tuple(args.subdomain)
    elif args.full_domain:
        settings["subdomain"] = None
    start = datetime.fromisoformat(args.start) if args.start else settings.get("start")
    stop = datetime.fromisoformat(args.stop) if args.stop else settings.get("stop")
    if start is None or stop is None:
        parser.error(
            f"no default period for {config['name']} {args.varname}, "
            "give --start and --stop"
        )
    start, stop = split_period(
        start, stop, settings["detection_period"], args.nparts, args.part
    )
    if start >= stop:
        print(f"Part {args.part}/{args.nparts}: nothing to do")
        return
    if args.nparts > 1:
        print(f"Part {args.part}/{args.nparts}: from {start} to {stop} (excluded)")
    detect(settings, args.varname, args.run, start, stop, args.overwrite)
