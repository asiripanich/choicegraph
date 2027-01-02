<!-- Copied from docs/ui-location.md by scripts/update_skills.py. Edit that page, not this copy. -->

# How far people go

**A model that chooses a zone, such as a workplace, a school or a destination, is shown by how far away the zone is.** Open it in
[Results](ui-results.md) and press **Even steps** to pick the distances yourself.


![workplace_location, open, in steps of 10 miles up to 60: a bar for each run in every band, and one last band for everyone beyond 60 miles](https://cg.amarin.dev/stable/_images/ui-distance-bands.png)

- **From** and **Maximum** are the ends of the steps, and **Step** is the width of each. Up to 50 bands fit.
- **Everyone beyond the maximum** is in one last band, such as **>60**, so the shares still add up to 100%.
- **Standard** goes back to the bands that the model's summary has. `choicegraph compare` and **Save these tables** always use those.

Each model keeps its own bands, and they stand in the address. They are counted from the tables of a run, so a run saved without its tables has the standard bands only.
