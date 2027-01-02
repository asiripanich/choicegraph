<!-- Copied from docs/ui-location.md by scripts/update_skills.py. Edit that page, not this copy. -->

# How far people go

**A model that chooses a zone, such as a workplace, a school or a destination, is shown by how far away the zone is.** Open it in
[Results](ui-results.md) and press **Even steps** to pick the distances yourself. Its [**Shadow pricing**](#shadow-pricing) tab shows whether each zone got as
many people as it should.


![workplace_location, open, in steps of 10 miles up to 60: a bar for each run in every band, and one last band for everyone beyond 60 miles](https://cg.amarin.dev/stable/_images/ui-distance-bands.png)

- **From** and **Maximum** are the ends of the steps, and **Step** is the width of each. Up to 50 bands fit.
- **Everyone beyond the maximum** is in one last band, such as **>60**, so the shares still add up to 100%.
- **Standard** goes back to the bands that the model's summary has. `choicegraph compare` and **Save these tables** always use those.

Each model keeps its own bands, and they stand in the address. They are counted from the tables of a run, so a run saved without its tables has the standard bands only.

## Shadow pricing

[Shadow prices](https://cg.amarin.dev/stable/models/shadow-pricing.html) keep a zone from getting more workers than it has jobs, or more pupils than school places. Click a workplace or school
model at the left, then **Shadow pricing**, to see whether they did. Tick several runs to compare them: each has its own colour and card.


![The Shadow pricing tab of workplace_location in two runs. Base, by simulation, did not settle and has a few zones far above the line. expected_demand settled after 24 rounds and keeps close to it. Under them, the share of zones still off after each round, and the zones furthest from their target](https://cg.amarin.dev/stable/_images/ui-shadow.png)

| Look at | It says |
|---|---|
| **Settled after 24 rounds** | every zone came near enough to its target, by the method's own test. **Did not settle** means that the rounds ended before that |
| the dots | a zone each. On the line, it got its target. Above it, too many chose it |
| **Share of zones still off** | whether more rounds would help: a line that is still falling needs more, and a flat one has stopped getting better |
| **Zones furthest from their target** | how many chose each zone in each run, and its price under that |

Point at a dot or at a row of the table: the same zone gets a ring in every run.

- **The price is added to the zone's utility.** Above 0 it draws people in, and below 0 it turns them away. The `simulation` method has no prices: it
  **closes** a zone that has its share.
- **A dot far above the line** is a crowded zone. On a sample of the households, `simulation` sends the last people to the few zones still open
  ([why](https://cg.amarin.dev/stable/models/shadow-pricing.html#crowded-zones-on-a-small-sample)).
- **With `expected`, dots spread a little around the line even when it settled.** Its prices fit the probabilities, and the choices are drawn from those by chance.
- **Filters don't change this tab**, as the prices are found for everyone at once.

A model that finds no shadow prices has no such tab, and neither has a [study](https://cg.amarin.dev/stable/studies.html), which keeps none of its runs' prices.
