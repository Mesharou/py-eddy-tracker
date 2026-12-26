"""Eddy identification on Okubo-Weiss (grid_height="ow")"""

from datetime import datetime

from numpy import array
import pytest

from py_eddy_tracker.data import get_demo_path
from py_eddy_tracker.dataset.grid import RegularGridDataset


@pytest.fixture(scope="module")
def grid():
    g = RegularGridDataset(
        get_demo_path("dt_med_allsat_phy_l4_20160515_20190101.nc"),
        "longitude",
        "latitude",
    )
    g.add_uv("adt")
    u_x = g.compute_stencil(g.grid("u"))
    u_y = g.compute_stencil(g.grid("u"), vertical=True)
    v_x = g.compute_stencil(g.grid("v"))
    v_y = g.compute_stencil(g.grid("v"), vertical=True)
    g.vars["ow"] = (u_x - v_y) ** 2 + (v_x + u_y) ** 2 - (v_x - u_y) ** 2
    g.vars["vort"] = v_x - u_y
    return g


@pytest.fixture(scope="module")
def eddies(grid):
    # OW is multiplied by 1e10 in eddy_identification, levels as in GIGATL runs
    return grid.eddy_identification(
        "ow",
        "u",
        "v",
        datetime(2019, 2, 23),
        z_min=-1,
        z_max=-0.01,
        step=0.01,
        force_height_unit="m",
        force_speed_unit="m/s",
        vorticity_name="vort",
    )


def test_ow_detection(eddies):
    a, c = eddies
    assert len(a) > 50
    assert len(c) > 50


def test_ow_polarity(grid, eddies):
    """Anticyclones must rotate clockwise (vorticity < 0), cyclones anticlockwise"""
    a, c = eddies
    vort = grid.vars["vort"]

    def vort_at_centre(e):
        return array(
            [
                vort[grid.nearest_grd_indice(float(x), float(y))]
                for x, y in zip(e.lon, e.lat)
            ]
        )

    # A few very small eddies have their centroid's nearest pixel outside the contour
    assert (vort_at_centre(a) < 0).mean() > 0.95
    assert (vort_at_centre(c) > 0).mean() > 0.95


@pytest.mark.parametrize("polarity", [0, 1], ids=["anticyclonic", "cyclonic"])
def test_ow_speed_contour_search_inward(eddies, polarity):
    """Both polarities are OW minima: the max-speed contour must be searched
    towards lower levels, for anticyclones as for cyclones"""
    e = eddies[polarity]
    # Several contours examined, not only the outer one
    assert (e.nb_contour_selected == 1).mean() < 0.05
    # Inner and max-speed contours are inside the outer one, so at lower OW
    assert (e.height_inner_contour <= e.height_external_contour).all()
    assert (e.height_max_speed_contour <= e.height_external_contour).all()
