"""
Eddy detection on GIGATL6 (6 km)

    python detection_gigatl6.py zeta run00
    python detection_gigatl6.py ow run00 --start 2008-01-01 --stop 2008-02-01

Files are 5-day files with 12-hourly records, aligned on 2004-01-15.
'ow' uses the settings of GIGATL3: isopycnal 27.6 (its index is read in the
'isopycnal' coordinate of the files), full domain, from 2006-01-01 to
2013-07-30 12:00, same detection parameters (pixel_limit scaled to the same
eddy sizes).
"""

from datetime import datetime, timedelta

from gigatl_detection import main

ORIGIN = datetime(2004, 1, 15)
RECORD = timedelta(hours=12)


def surf_file(file_start, file_counter):
    # First and last records of the file are in its name
    file_stop = file_start + timedelta(days=4.5)
    return f"./HIS/GIGATL6_1h_inst_surf_{file_start:%Y-%m-%d}-{file_stop:%Y-%m-%d}.nc"


def iso_file(file_start, file_counter):
    return f"./iso/gigatl6_1h_isopycnal_section.{file_counter:05}.nc"


CONFIG = dict(
    name="gigatl6_1h",
    origin=ORIGIN,
    file_period=timedelta(days=5),
    record_period=RECORD,
    detection_period=RECORD,
    # Same period as GIGATL3: records 1434 to 6969 (stop is excluded); the
    # original GIGATL6 script used records 1440 to 5999
    start=datetime(2006, 1, 1),
    stop=ORIGIN + 6970 * RECORD,
    subdomain=None,  # full domain, e.g. (400, 1200, 400, 1200) for a subdomain
    xlim=(250, 360),
    ylim=None,
    varnames=dict(
        zeta=dict(
            filename=surf_file,
            gridname=None,
            lon="nav_lon_rho",
            lat="nav_lat_rho",
            s_rho=-1,
            level=0,  # depth used in output names
            detection=dict(
                z_min=-2,
                z_max=1.5,
                step=0.02,
                # Same eddy sizes as GIGATL3: max number of pixels / (6 km / 3 km) ** 2
                pixel_limit=(10, 2000 // 4),
                shape_error=40,
                force_height_unit="m",
                force_speed_unit="m/s",
            ),
        ),
        ow=dict(
            filename=iso_file,
            gridname=None,
            lon="lon",
            lat="lat",
            isopycnal=27.6,  # density, index found in level_name of each file
            level_name="isopycnal",
            detection=dict(
                # Same as GIGATL3, ow is multiplied by 1e10 in eddy_identification
                z_min=-10,
                z_max=-0.01,
                step=0.01,
                # Same eddy sizes as GIGATL3: max number of pixels / (6 km / 3 km) ** 2
                pixel_limit=(10, 2000 // 4),
                shape_error=55,
                mle=1,
                force_height_unit="m",
                force_speed_unit="m/s",
                vorticity_name="vrt",
            ),
        ),
    ),
)

if __name__ == "__main__":
    main(CONFIG)
