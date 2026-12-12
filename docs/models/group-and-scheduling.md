# Group choices and scheduling

Both are written in YAML like any other model. The code that runs them lives in the
library, so no project writes its own loop.

## Group choices

`type: joint` chooses one alternative for every member of a group at once, such as
a household's daily activity pattern (mandatory, non-mandatory or home for each
person) or which members join a joint tour.

```yaml
model: cdap
type: joint
group: household_id
member: person_id
order: cdap_rank
member_type: ptype
member_alternatives: [M, N, H]
max_members: 5
member_model: cdap_indiv        # utilities of each member on their own
overflow_model: cdap_extra      # members beyond max_members
coefficients: cdap.csv
interactions:
  - {alt: H, types: [1, 1], coef: coef_H_11}
  - {alt: M, types: [1, 2], coef: coef_M_12}
```

- Joint alternatives are the combinations of member alternatives.
- Member utilities come from an ordinary member-level model.
- Interaction terms add utility when members of given types share an alternative.
- Members beyond `max_members` take their alternative from the overflow model.
- An optional `constraint` removes combinations that break a rule.

## Scheduling

A scheduling model chooses a start and end for each tour from a table of
alternatives, and reads each owner's free time windows under `tt.`:

| name | meaning |
|---|---|
| `tt.fits` | the alternative fits the person's free time; use it as the availability |
| `tt.adjacent_before`, `tt.adjacent_after` | free time next to the alternative |
| `tt.ends_at_start`, `tt.begins_at_end` | an earlier tour ends when this one starts, or starts when it ends |
| `tt.remaining` | free time left |

Joint tours read the union of their members' windows and write to all of them.

```yaml
model: work_tour_schedule
alternatives: [tdd]
alternatives_from:
  grid: {start: 5..23, end: start..23}
  columns: {duration: end - start}
availability:
  tdd: tt.fits
sequence:
  rounds: tour_num                  # first tours for everyone, then second tours
  timetable: person                 # whose windows each choice fills
  carry: [start, end]               # seen by the next round as start_previous, end_previous
```

Each choice changes the windows the next one sees, so scheduling and group choices
run as micro simulation.

:::{note}
**Planned:** interactions in a CSV beside the spec instead of a long list.
:::

Without `timetable:`, a `sequence:` chooses one round at a time with no windows
(a household's first vehicle, then its second). Each round prepares the choosers
afresh after the round before stored its `keep:` columns, so the next round sees
what was chosen:

```yaml
sequence: {rounds: vehicle_num, keep: [body_type, fuel_type]}
```
