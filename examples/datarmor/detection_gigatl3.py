"""
Eddy detection on GIGATL3 (3 km)

    python detection_gigatl3.py ow med0
    python detection_gigatl3.py ow med0 --start 2007-03-25 --stop 2007-04-25
    python detection_gigatl3.py ow iso278 --isopycnal 27.8 --full-domain --start 2008-01-01 --stop 2008-02-01

'ow' reads isopycnal sections (u, v, ow, vrt on isopycnals, with lon/lat) in 5-day
files with 12-hourly records, named by the number of their first record from
2004-01-15: gigatl3_1h_isopycnal_section.02330.nc, .02340.nc ... in ISO
By default, isopycnal 27.6 (its index is read in the 'isopycnal' coordinate of
the files) on the subdomain of the Mediterranean outflow (meddies), from record
2330 (2007-03-25) to record 6000.

A detection takes about 3 minutes on the meddies subdomain: split long periods
in several jobs with --start/--stop to stay within the walltime.
"""

from datetime import datetime, timedelta

from gigatl_detection import main

MEGATL = "/scale/project/megatl/"
ISO = MEGATL + "EDDY/gigatl3/iso2/"
ORIGIN = datetime(2004, 1, 15)
RECORD = timedelta(hours=12)


def iso_file(file_start, file_counter):
    return f"{ISO}gigatl3_1h_isopycnal_section.{file_counter:05}.nc"


def surf_file(file_start, file_counter):
    return (
        f"{MEGATL}GIGATL3/GIGATL3_1h/SURF/final/gigatl3_surf.{file_start:%Y-%m-%d}.nc"
    )


CONFIG = dict(
    name="gigatl3_1h",
    origin=ORIGIN,
    file_period=timedelta(days=5),
    record_period=RECORD,
    detection_period=RECORD,
    start=ORIGIN + 2330 * RECORD,
    stop=ORIGIN + 6000 * RECORD,
    # Meddies, the full domain is (0, 3001, 0, 4001)
    subdomain=(1600, 2600, 2000, 2800),
    xlim=None,
    ylim=None,
    varnames=dict(
        ow=dict(
            filename=iso_file,
            gridname=None,
            lon="lon",
            lat="lat",
            isopycnal=27.6,  # density, index found in level_name of each file
            level_name="isopycnal",
            detection=dict(
                # ow is multiplied by 1e10 in eddy_identification
                z_min=-10,
                z_max=-0.01,
                step=0.01,
                pixel_limit=(10, 20000),
                shape_error=55,
                mle=1,
                force_height_unit="m",
                force_speed_unit="m/s",
                vorticity_name="vrt",
            ),
        ),
        # CHECK: surface files assumed to follow GIGATL1 (daily files, hourly
        # records, coordinates in the grid file), adapt to the actual outputs
        # (history files were in MEGATL + "GIGATL3/GIGATL3_1h/HIS")
        zeta=dict(
            filename=surf_file,
            gridname=MEGATL + "GIGATL3/gigatl3_grd.nc",
            lon="lon_rho",
            lat="lat_rho",
            s_rho=-1,
            level=0,  # depth used in output names
            origin=ORIGIN,  # any midnight: files start at 00:00
            file_period=timedelta(days=1),
            record_period=timedelta(hours=1),
            detection_period=timedelta(hours=12),
            # No default period: give --start and --stop
            start=None,
            stop=None,
            subdomain=None,
            detection=dict(
                z_min=-2,
                z_max=1.5,
                step=0.02,
                # Same eddy sizes as GIGATL6: max number of pixels * (6 km / 3 km) ** 2
                pixel_limit=(10, 2000 * 4),
                shape_error=40,
                force_height_unit="m",
                force_speed_unit="m/s",
            ),
        ),
    ),
)

if __name__ == "__main__":
    main(CONFIG)
