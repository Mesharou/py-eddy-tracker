"""
Eddy detection on GIGATL1 (1 km)

    python detection_gigatl1.py zeta run00 --start 2008-01-01 --stop 2008-02-01

Surface files are daily files with hourly records, coordinates are in the grid file.
Detection is done every 12 hours.
"""

from datetime import datetime, timedelta

from gigatl_detection import main

FOLDER = "/scale/project/megatl/GIGATL1/"


def surf_file(file_start, file_counter):
    return f"{FOLDER}GIGATL1_1h/SURF/final/gigatl1_surf.{file_start:%Y-%m-%d}.nc"


CONFIG = dict(
    name="gigatl1_1h",
    origin=datetime(2004, 1, 15),  # any midnight: files start at 00:00
    file_period=timedelta(days=1),
    record_period=timedelta(hours=1),
    detection_period=timedelta(hours=12),
    # No default period: give --start and --stop
    start=None,
    stop=None,
    # Full domain is large, e.g. (0, 1600, 0, 2000) for a subdomain
    subdomain=None,
    xlim=None,
    ylim=None,
    varnames=dict(
        zeta=dict(
            filename=surf_file,
            gridname=FOLDER + "gigatl1_grd.nc",
            lon="lon_rho",
            lat="lat_rho",
            s_rho=-1,
            level=0,  # depth used in output names
            detection=dict(
                z_min=-2,
                z_max=1.5,
                step=0.02,
                # Same eddy sizes as GIGATL6: max number of pixels * (6 km / 1 km) ** 2
                pixel_limit=(10, 2000 * 36),
                shape_error=40,
                force_height_unit="m",
                force_speed_unit="m/s",
            ),
        ),
        # 'ow' needs isopycnal files with u, v, ow and vrt: add an entry like in
        # detection_gigatl6.py when they exist
    ),
)

if __name__ == "__main__":
    main(CONFIG)
