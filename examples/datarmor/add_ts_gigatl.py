"""
Temperature and salinity of eddies along their tracks, on the isopycnal where
they were detected

    python add_ts_gigatl.py gigatl3 TRACKS                    # both polarities
    python add_ts_gigatl.py gigatl3 TRACKS --polarity Cyclonic --method center
    python add_ts_gigatl.py gigatl3 TRACKS --method contour --contour effective
    python add_ts_gigatl.py gigatl3 TRACKS --start 2007-03-25 --stop 2007-03-30

TRACKS is the folder of Anticyclonic.nc and Cyclonic.nc written by EddyTracking.
Isopycnal files, dates and isopycnal are the ones of 'ow' in detection_SIMUL.py
(the same scripts folder is needed).

--method:
- center: value at the center of the eddy, variables 'temp' and 'salt'. The
  center is the extremum of 'ow' (longitude_max, latitude_max), with a bilinear
  interpolation between the 4 grid points around it
- contour: average of the grid points inside the contour, variables 'temp_mean'
  and 'salt_mean'. --contour is 'speed' (contour of maximal mean speed, by
  default) or 'effective' (outermost contour)
- both (default): the 4 variables

Results are copies of the track files with these variables, in TRACKS/with_TS/
(or --save-dir). Track files themselves are not modified: py-eddy-tracker can't
load a file with variables that it doesn't know.

Where the isopycnal doesn't exist (below the bottom, or outcropped) or values are
unrealistic (see VALID), grid points are left out, and values are missing if none is left. Detections out of
--start/--stop are missing too. Averages are also missing for detections added by
the tracking between two real ones (observation_flag = 1): they have a position,
but no contour.
"""

import argparse
from collections import defaultdict
from datetime import datetime, timedelta
import importlib
from multiprocessing import get_context
import os
import shutil
import sys
import time

from gigatl_detection import isopycnal_index, locate, settings_for
from netCDF4 import Dataset
from numba import njit
import numpy as np
from scipy.spatial import cKDTree

POLARITIES = ("Anticyclonic", "Cyclonic")
VARNAMES = ("temp", "salt")
LONG_NAMES = dict(temp="Potential temperature", salt="Salinity")
UNITS = dict(temp="degrees_Celsius", salt="1")
# Realistic range. Isopycnal files have a few unrealistic values (up to 1e7), near
# places where the isopycnal doesn't exist: they are left out like missing points
VALID = dict(temp=(-3.0, 30.0), salt=(30.0, 42.0))

# Data shared with the processes (inherited by fork)
SHARED = dict()


@njit(cache=True)
def interpolate_center(x, y, j0, i0, lon, lat, field):
    """Bilinear interpolation at (x, y), (j0, i0) is the nearest grid point"""
    ny, nx = lon.shape
    out = np.full(x.size, np.nan, dtype="f4")
    for k in range(x.size):
        j, i = j0[k], i0[k]
        if j < 1 or i < 1 or j > ny - 2 or i > nx - 2:
            continue
        # Position from the nearest point in grid steps (local linear grid)
        a = wrap(lon[j, i + 1] - lon[j, i - 1]) / 2
        b = wrap(lon[j + 1, i] - lon[j - 1, i]) / 2
        c = (lat[j, i + 1] - lat[j, i - 1]) / 2
        d = (lat[j + 1, i] - lat[j - 1, i]) / 2
        det = a * d - b * c
        dx, dy = wrap(x[k] - lon[j, i]), y[k] - lat[j, i]
        di, dj = (d * dx - b * dy) / det, (a * dy - c * dx) / det
        if abs(di) > 1 or abs(dj) > 1:
            continue  # out of the grid
        si, sj = (1 if di >= 0 else -1), (1 if dj >= 0 else -1)
        di, dj = abs(di), abs(dj)
        total = weights = 0.0
        for jj, wj in ((j, 1 - dj), (j + sj, dj)):
            for ii, wi in ((i, 1 - di), (i + si, di)):
                if not np.isnan(field[jj, ii]):
                    total += wi * wj * field[jj, ii]
                    weights += wi * wj
        if weights >= 0.5:
            out[k] = total / weights
    return out


@njit(cache=True)
def wrap(dx):
    """Difference of longitudes in [-180, 180["""
    return (dx + 180.0) % 360.0 - 180.0


@njit(cache=True)
def average_contour(xc, yc, x, y, j0, i0, lon, lat, fields):
    """
    Average of fields (nb_fields, ny, nx) on grid points inside each contour
    (xc, yc), (j0, i0) is the grid point nearest to (x, y), near the contour
    """
    ny, nx = lon.shape
    nb, nv = xc.shape
    nf = fields.shape[0]
    out = np.full((nf, nb), np.nan, dtype="f4")
    inside = np.zeros(nb, dtype="i4")
    px, py = np.empty(nv), np.empty(nv)
    for k in range(nb):
        j, i = min(max(j0[k], 1), ny - 2), min(max(i0[k], 1), nx - 2)
        a = wrap(lon[j, i + 1] - lon[j, i - 1]) / 2
        b = wrap(lon[j + 1, i] - lon[j - 1, i]) / 2
        c = (lat[j, i + 1] - lat[j, i - 1]) / 2
        d = (lat[j + 1, i] - lat[j - 1, i]) / 2
        det = a * d - b * c
        # Box of the contour in grid points, wide enough for a curved grid
        i_min = j_min = 1e9
        i_max = j_max = -1e9
        for v in range(nv):
            px[v], py[v] = wrap(xc[k, v] - lon[j, i]), yc[k, v] - lat[j, i]
            di = (d * px[v] - b * py[v]) / det
            dj = (a * py[v] - c * px[v]) / det
            i_min, i_max = min(i_min, di), max(i_max, di)
            j_min, j_max = min(j_min, dj), max(j_max, dj)
        margin = 3 + 0.1 * max(i_max - i_min, j_max - j_min)
        i_start = max(int(i + i_min - margin), 0)
        i_stop = min(int(i + i_max + margin) + 1, nx)
        j_start = max(int(j + j_min - margin), 0)
        j_stop = min(int(j + j_max + margin) + 1, ny)
        total, count = np.zeros(nf), np.zeros(nf)
        for jj in range(j_start, j_stop):
            for ii in range(i_start, i_stop):
                x_, y_ = wrap(lon[jj, ii] - lon[j, i]), lat[jj, ii] - lat[j, i]
                # Number of crossings of a half line starting from the point
                odd = False
                w = nv - 1
                for v in range(nv):
                    if (py[v] > y_) != (py[w] > y_) and x_ < px[v] + (px[w] - px[v]) * (
                        y_ - py[v]
                    ) / (py[w] - py[v]):
                        odd = not odd
                    w = v
                if not odd:
                    continue
                inside[k] += 1
                for n in range(nf):
                    if not np.isnan(fields[n, jj, ii]):
                        total[n] += fields[n, jj, ii]
                        count[n] += 1
        for n in range(nf):
            if count[n] > 0:
                out[n, k] = total[n] / count[n]
    return out, inside


def read_field(nc, varname, record, level):
    field = np.ma.filled(
        np.ma.asarray(nc.variables[varname][record, level], dtype="f4"), np.nan
    )
    v_min, v_max = VALID[varname]
    with np.errstate(invalid="ignore"):
        field[~((field >= v_min) & (field <= v_max))] = np.nan
    return field


def process_file(task):
    """All detections in one isopycnal file, returns their indexes and values"""
    filename, records = task
    s = SHARED
    values, indexes, nb_empty = defaultdict(list), list(), 0
    with Dataset(filename) as nc:
        level = isopycnal_index(filename, s["level_name"], s["isopycnal"])
        for record, index in records:
            fields = np.array([read_field(nc, v, record, level) for v in VARNAMES])
            x, y, j, i = s["x"][index], s["y"][index], s["j"][index], s["i"][index]
            grid = s["lon"], s["lat"]
            indexes.append(index)
            if s["method"] in ("center", "both"):
                for varname, field in zip(VARNAMES, fields):
                    values[varname].append(interpolate_center(x, y, j, i, *grid, field))
            if s["method"] in ("contour", "both"):
                xc = s["xc"][index] * s["xc_scale"][0] + s["xc_scale"][1]
                yc = s["yc"][index] * s["yc_scale"][0] + s["yc_scale"][1]
                means, inside = average_contour(xc, yc, x, y, j, i, *grid, fields)
                nb_empty += (inside == 0).sum()
                for varname, mean in zip(VARNAMES, means):
                    values[varname + "_mean"].append(mean)
    values = {k: np.concatenate(v) for k, v in values.items()}
    return filename, np.concatenate(indexes), values, nb_empty


def packed(variable):
    """Values as they are stored (2 bytes for contours), scale factor and offset"""
    variable.set_auto_maskandscale(False)
    scale = getattr(variable, "scale_factor", 1.0), getattr(variable, "add_offset", 0.0)
    return variable[:], scale


def to_xyz(lon, lat):
    lon, lat = np.radians(lon, dtype="f8"), np.radians(lat, dtype="f8")
    return np.stack(
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1
    )


def group_by_file(config, times, start, stop):
    """{filename: [(record, indexes of detections)]} from times (days since 1950)"""
    step = config["record_period"] / timedelta(days=1)
    first = (config["origin"] - datetime(1950, 1, 1)) / timedelta(days=1)
    number = np.rint((times - first) / step).astype("i8")
    if np.abs(times - first - number * step).max() > 0.01:
        raise ValueError(
            "dates of the tracks aren't the ones of the isopycnal files: were they "
            "cut to whole days?"
        )
    order = np.argsort(number, kind="stable")
    numbers, i_start = np.unique(number[order], return_index=True)
    files = defaultdict(list)
    for n, index in zip(numbers, np.split(order, i_start[1:])):
        date = config["origin"] + int(n) * config["record_period"]
        if (start and date < start) or (stop and date >= stop):
            continue
        file_start, file_counter, record = locate(config, date)
        filename = os.path.expanduser(config["filename"](file_start, file_counter))
        files[filename].append((record, index))
    return files


def add_ts(polarity, config, args):
    source = os.path.join(args.tracks, polarity + ".nc")
    out = os.path.join(args.save_dir, polarity + ".nc")
    if os.path.exists(out) and os.path.samefile(source, out):
        raise ValueError("--save-dir must not be the folder of the tracks")
    t0 = time.time()
    with Dataset(source) as nc:
        times = np.asarray(nc.variables["time"][:], dtype="f8")
        x = np.asarray(nc.variables["longitude_max"][:], dtype="f8")
        y = np.asarray(nc.variables["latitude_max"][:], dtype="f8")
        virtual = np.asarray(nc.variables["observation_flag"][:]) == 1
        if args.method != "center":
            for key, name in (("xc", "longitude"), ("yc", "latitude")):
                variable = nc.variables[f"{args.contour}_contour_{name}"]
                SHARED[key], SHARED[key + "_scale"] = packed(variable)
    files = group_by_file(config, times, args.start, args.stop)
    nb_obs = sum(len(index) for records in files.values() for _, index in records)
    print(f"{source}: {len(times)} detections, {nb_obs} to do in {len(files)} files")
    if not files:
        raise ValueError("no detection between --start and --stop")
    missing = [f for f in sorted(files) if not os.path.exists(f)]
    if missing:
        raise FileNotFoundError(
            f"{len(missing)} isopycnal file(s) missing, e.g. {', '.join(missing[:5])}"
        )

    # Grid (the same for all files), and grid point nearest to each detection
    gridname = config.get("gridname") or min(files)
    with Dataset(os.path.expanduser(gridname)) as nc:
        lon = np.asarray(nc.variables[config["lon"]][:], dtype="f8")
        lat = np.asarray(nc.variables[config["lat"]][:], dtype="f8")
    tree = cKDTree(to_xyz(lon, lat).reshape(-1, 3), balanced_tree=False)
    nearest = tree.query(to_xyz(x, y), workers=args.nproc)[1]
    del tree
    j, i = np.unravel_index(nearest, lon.shape)
    SHARED.update(x=x, y=y, j=j, i=i, lon=lon, lat=lat, method=args.method)
    SHARED.update(
        isopycnal=float(config["isopycnal"]),
        level_name=config.get("level_name", "isopycnal"),
    )
    print(f"  tracks and grid read in {time.time() - t0:.0f} s", flush=True)

    names = list()
    if args.method != "contour":
        names.extend(VARNAMES)
    if args.method != "center":
        names.extend(v + "_mean" for v in VARNAMES)
    results = {name: np.full(len(times), np.nan, dtype="f4") for name in names}
    nb_empty = 0
    with get_context("fork").Pool(args.nproc) as pool:
        tasks = sorted(files.items())
        for n, (filename, index, values, empty) in enumerate(
            pool.imap_unordered(process_file, tasks), 1
        ):
            for name in names:
                results[name][index] = values[name]
            nb_empty += empty
            print(
                f"  {n}/{len(tasks)} {os.path.basename(filename)} "
                f"({time.time() - t0:.0f} s)",
                flush=True,
            )

    done = np.concatenate([index for r in files.values() for _, index in r])
    for name in names:
        v = results[name][done]
        ok = ~np.isnan(v)
        text = f"  {name}: {(~ok).sum()} missing of {len(v)}"
        if ok.any():
            text += f", from {v[ok].min():.3f} to {v[ok].max():.3f}"
        print(text)
    if nb_empty:
        print(
            f"  no average for {nb_empty} detections without any grid point inside "
            f"their contour ({virtual[done].sum()} detections were added by the "
            "tracking, without contour)"
        )

    # Written under another name, to never leave an incomplete file
    shutil.copyfile(source, out + ".tmp")
    with Dataset(out + ".tmp", "a") as nc:
        for name in names:
            if name in nc.variables:
                variable = nc.variables[name]
            else:
                variable = nc.createVariable(
                    name, "f4", ("obs",), zlib=True, complevel=1, fill_value=np.nan
                )
            varname = name.split("_")[0]
            where = "at the center (longitude_max, latitude_max)"
            if name.endswith("_mean"):
                where = f"averaged inside the {args.contour} contour"
            variable.long_name = (
                f"{LONG_NAMES[varname]} {where}, on isopycnal {config['isopycnal']}"
            )
            variable.units = UNITS[varname]
            variable[:] = results[name]
    os.replace(out + ".tmp", out)
    print(f"  written in {out} ({time.time() - t0:.0f} s)", flush=True)


def main():
    parser = argparse.ArgumentParser(
        description="Add temperature and salinity to eddy tracks"
    )
    parser.add_argument("simul", help="gigatl1, gigatl3 or gigatl6")
    parser.add_argument("tracks", help="folder of Anticyclonic.nc and Cyclonic.nc")
    parser.add_argument(
        "--method", choices=("center", "contour", "both"), default="both"
    )
    parser.add_argument("--contour", choices=("speed", "effective"), default="speed")
    parser.add_argument("--polarity", choices=POLARITIES, help="default: both")
    parser.add_argument("--save-dir", help="default: TRACKS/with_TS")
    parser.add_argument(
        "--isopycnal", type=float, help="default: the one of detection_SIMUL.py"
    )
    parser.add_argument("--start", help="first date YYYY-MM-DD[THH]")
    parser.add_argument("--stop", help="end date (excluded) YYYY-MM-DD[THH]")
    parser.add_argument("--nproc", type=int, default=1, help="number of processes")
    args = parser.parse_args()
    args.start = datetime.fromisoformat(args.start) if args.start else None
    args.stop = datetime.fromisoformat(args.stop) if args.stop else None
    args.save_dir = args.save_dir or os.path.join(args.tracks, "with_TS")

    config = settings_for(
        importlib.import_module(f"detection_{args.simul}").CONFIG, "ow"
    )
    if args.isopycnal is not None:
        config["isopycnal"] = args.isopycnal
    if config.get("isopycnal") is None:
        parser.error(f"no isopycnal in detection_{args.simul}.py, give --isopycnal")
    os.makedirs(args.save_dir, exist_ok=True)
    for polarity in [args.polarity] if args.polarity else POLARITIES:
        add_ts(polarity, config, args)


if __name__ == "__main__":
    sys.exit(main())
