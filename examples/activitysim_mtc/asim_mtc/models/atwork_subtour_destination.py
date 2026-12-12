"""At-work subtour destination: atwork_subtour_destination.yaml/.csv/coefficients via _tourdest
(one segment 'atwork', size selector atwork, origin = workplace zone, periods 14/14),
inputs at the atwork_subtour_frequency checkpoint."""

from asim_mtc.models._tourdest import TourDest

STEP = "atwork_subtour_destination"
TD = TourDest(
    STEP,
    "atwork_subtour_destination.yaml",
    "atwork",
    "atwork",
    {"atwork": "atwork"},
    "workplace_zone_id",
    "atwork_subtour_frequency",
    purpose="atwork",
)
build, run, check = TD.build, TD.run, TD.check

if __name__ == "__main__":
    m = build()
    print(m.rows, "rows;", m.skipped)
    print(check())
