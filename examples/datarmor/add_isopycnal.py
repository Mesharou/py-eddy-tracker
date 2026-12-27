"""
Add the coordinates missing in some GIGATL3 isopycnal files (isopycnal, lon and
lat), copied from a file that has them. Data of the files isn't changed.

    python add_isopycnal.py 490 790 2000 2370 2390 2400 2410 2440 2450 2460 2470 2480 2490

Arguments are the counters of the files to fix (gigatl3_1h_isopycnal_section.NNNNN.nc).
A variable is added only if the file has the same dimensions as the reference
file for it; files that already have it are left as they are. The values of
isopycnal are copied as they are: check that the files to fix were made with
the same isopycnals as the reference.
"""

import argparse

from netCDF4 import Dataset

ISO = "/scale/project/megatl/EDDY/gigatl3/iso2/gigatl3_1h_isopycnal_section.{:05d}.nc"
VARIABLES = ("isopycnal", "lon", "lat")

parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
parser.add_argument("counters", type=int, nargs="+", help="counters of the files")
parser.add_argument("--reference", type=int, default=2330, help="file with them")
parser.add_argument("--iso", default=ISO, help="file name pattern")
args = parser.parse_args()

reference = {}
with Dataset(args.iso.format(args.reference)) as nc:
    for name in VARIABLES:
        var = nc[name]
        reference[name] = dict(
            values=var[:],
            dtype=var.dtype,
            dimensions=var.dimensions,
            sizes=[len(nc.dimensions[d]) for d in var.dimensions],
            attrs={k: var.getncattr(k) for k in var.ncattrs()},
        )
print("isopycnal of the reference:", list(reference["isopycnal"]["values"]))

for counter in args.counters:
    filename = args.iso.format(counter)
    with Dataset(filename, "a") as nc:
        for name, ref in reference.items():
            if name in nc.variables:
                print(f"{filename}: {name} already there")
                continue
            sizes = [
                len(nc.dimensions[d]) if d in nc.dimensions else None
                for d in ref["dimensions"]
            ]
            if sizes != ref["sizes"]:
                print(
                    f"{filename}: {name} NOT added, dimensions {sizes} != {ref['sizes']}"
                )
                continue
            var = nc.createVariable(name, ref["dtype"], ref["dimensions"])
            var.setncatts(ref["attrs"])
            var[:] = ref["values"]
            print(f"{filename}: {name} added")
