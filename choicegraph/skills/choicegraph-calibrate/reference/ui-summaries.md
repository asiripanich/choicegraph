<!-- Copied from docs/ui-summaries.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Your own summaries and groups

**A summary is a table that every run reports, such as the share of each mode. A segment is a group of people to look at, such as low-income households.**
On the Results tab you make both with a few clicks. Runs that you saved before show them at once: nothing runs again.


| You ask | Use |
| --- | --- |
| How does each income group travel? How old are the people who go by bus? | [a summary](#make-a-summary): one more table for every run |
| What does this scenario do to low-income households? | [a segment](#save-a-group): every table, for these people only |

## Make a summary

On the Results tab, **+ New summary** stands under the list of choice models. It opens a page of three parts.

![a new summary: the rows of tours, the share of each tour mode within each income group, and below, the table counted in the run base](https://cg.amarin.dev/stable/_images/ui-summary-new.png)

**1. What it counts.** Pick a table: households, people, tours or trips. **Only where** keeps some of the rows, such as `purpose == 'work'`.

**2. What it shows.** One of three:

| | What you get | Example |
| --- | --- | --- |
| **Shares** | how rows divide over the values of a column | tours by mode |
| **Spread** | how a number spreads over ranges that you give | people of 0 to 18, 18 to 40, 40 and more |
| **One number** | a count, a total, an average, the smallest or the largest | the average distance of a trip |

**Within each** or **For each** splits it by one more column, or by several.

**3. What it says** is the table itself, counted in a saved run while you change the boxes. A mistake is explained there too.

Give it a name and press **Save the summary**. It opens on the Results tab, for every run that is ticked:

![the new summary for two runs: the change of each mode's share in each income group when transit fares are halved, with its range. The train gains 18.0 points among low incomes and 11.1 among high incomes](https://cg.amarin.dev/stable/_images/ui-summary.png)

## Change or delete one

**Change** on a panel opens the same page for that summary. For a headline figure, click its name.

- **A summary of a starter** can be changed too. Your project keeps its own version, and **Undo this project's change** goes back to the starter's.
- **Delete** takes a summary out of the runs to come. A run that was made with it keeps it.
- **One that Python code works out** is shown with the name of its function, and is changed in that code.
- **One that a calibration needs** can't be deleted, or changed so that the calibration no longer reads. The page says which calibration it is.

## Save a group

Under **Who and what to count**, [set filters](https://cg.amarin.dev/stable/ui-results.html#filters-and-segments), then **Save as segment** to give them a name. It shows the lines that it
adds to `segments.yaml`, and **Save segment** writes them. Every table now counts these people only, and the name is in the list for next time.

Pick a saved segment, and **Change** beside it opens its name and what it is:

![the segment poor gets another name and a few words: the page shows the lines of segments.yaml that change](https://cg.amarin.dev/stable/_images/ui-segment-change.png)

To change who is in it, change its filters, press **Save as segment**, and keep the name: **Replace the segment**.

## In the files

A summary is one line of the package's `models/summaries.yaml`, and a segment is a few lines of `segments.yaml`. The app changes these lines only, and
your comments stay. You can write both by hand: see [Summaries and targets](summaries.md) and [Segments](https://cg.amarin.dev/stable/segments.html).
