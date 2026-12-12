"""Tour mode choice: the Python version of specs/tour_mode.yaml.

Same coefficients file, same parsed spec, same probabilities.
"""
from stmchoice.dsl import alternative, chooser, coef, dest, hh, model, nest, person, skim


def cost(dollars):
    """Cost sensitivity scaled by household income; shared by every priced mode."""
    return coef.b_cost * dollars / hh.income_k


spec = model(
    "tour_mode",
    choosers="tours",
    od=dict(orig=chooser.home_zone, dest=chooser.dest_zone, period=chooser.period),
    segment_by=chooser.purpose,
    coefficients="../coefficients/tour_mode.csv",
    alternatives=dict(
        car_driver=alternative(
            coef.asc_car_driver
            + coef.b_ivt * skim.car_time
            + cost(skim.car_cost + dest.parking_cost)
            + coef.b_cars * hh.cars,
            available=person.licensed_adult & (hh.cars > 0),
        ),
        car_passenger=alternative(
            coef.asc_car_passenger
            + coef.b_ivt * skim.car_time,
        ),
        pt=alternative(
            coef.asc_pt
            + coef.b_ivt * skim.pt_ivt
            + coef.b_wait * skim.pt_wait
            + cost(skim.pt_fare),
            available=skim.pt_ivt < 999,
        ),
        walk=alternative(
            coef.asc_walk
            + coef.b_walk_dist * skim.dist,
            available=skim.dist <= 3,
        ),
    ),
    nests=dict(car=nest(coef.mu_car, ["car_driver", "car_passenger"])),
)
