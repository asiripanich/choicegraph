"""Work destination choice: the Python version of specs/work_destination.yaml."""
from choicegraph.dsl import alternative, chooser, coef, dest, logsum, model, od

spec = model(
    "work_destination",
    choosers="tours",
    filter=chooser.purpose == "work",
    alternatives_from="zones",
    od=dict(orig=chooser.home_zone, period=chooser.period),
    coefficients="../coefficients/work_destination.csv",
    alternatives=dict(
        zone=alternative(
            dest.log_jobs
            + coef.theta_logsum * logsum.tour_mode
            + coef.b_dist * od.dist
            + coef.b_cbd * dest.is_cbd
        ),
    ),
)
