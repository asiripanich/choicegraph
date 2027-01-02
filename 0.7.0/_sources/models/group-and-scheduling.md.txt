# Group choices and scheduling

Both are written in YAML like any other model. The code that runs them lives in the
library, so no project writes its own loop.

**Coming from ActivitySim:** these are ActivitySim's `cdap_simulate`, joint tour participation and the tour and
trip scheduling models, with the same alternatives files, checked against ActivitySim
([coverage](../extensions/activitysim/coverage.md)).

## Group choices

`type: activitysim.joint` chooses one alternative for every member of a group at once,
such as a household's daily activity pattern (mandatory, non-mandatory or home for each
person) or which members join a joint tour. The spec type belongs to the activitysim
extension, not the core, and runs through its [cdap kind](../extensions/activitysim/kinds.md):
the step names `kind: activitysim.cdap`, which ranks the members and runs the choice.

```{raw} html
:file: ../_generated/showcase/cdap.html
```

```yaml
# cdap.yaml, with its coefficients in cdap.csv
type: activitysim.joint
group: household_id
member: person_id
order: cdap_rank
member_type: ptype
member_alternatives: [M, N, H]
max_members: 5
member_model: cdap_indiv        # utilities of each member on their own
overflow_model: cdap_extra      # members beyond max_members
interactions:
  - {alt: H, types: [1, 1], coef: coef_H_11}
  - {alt: M, types: [1, 2], coef: coef_M_12}
```

- Joint alternatives are the combinations of member alternatives.
- Member utilities come from an ordinary member-level model.
- Interaction terms add utility when members of given types share an alternative.
- Members beyond `max_members` take their alternative from the overflow model.
- An optional `constraint` removes combinations that break a rule.

A group can also take a yes/no option together with its combination, such as
ActivitySim's CDAP joint tour option: does the household make a joint tour today.
`group_option:` adds every combination again with the option taken, labelled with the
option's label after the members' letters (`MNJ`):

```yaml
group_option:
  label: J
  requires: "n('M') + n('N') >= 2"     # only open where two members go out
  member_model: cdap_joint_tour.yaml   # each member's extra utility when the option is taken
  terms:                               # group terms added when the option is taken
    - {when: "n('M', member.adult) + n('N', member.adult) == 0", coef: coef_all_adults_home}
  skip_all_members: true               # all_members interactions leave the option's combinations out
```

- `requires` makes the option's combinations unavailable where it is false.
- `member_model` adds each member's utility of their own alternative; `terms` add a
  coefficient where their rule holds. Term coefficients come from the member model's
  coefficients file when there is one, else from the joint spec's. At least one of the
  two is needed.
- `skip_all_members` reproduces ActivitySim, which adds its all-member interactions to
  `MMM` but not to `MMMJ`. Pair and triple interactions apply either way.
- The groups' choices carry an `option` column. A kind stores it: the cdap kind writes it
  to `households.has_joint_tour`.

## Scheduling

A scheduling model chooses a start and end for each tour from a table of
alternatives, and reads each owner's free time windows under `tt.`:

| name | meaning |
|---|---|
| `tt.fits` | the alternative fits the person's free time; use it as the availability |
| `tt.adjacent_before`, `tt.adjacent_after` | free time next to the alternative |
| `tt.ends_at_start`, `tt.begins_at_end` | an earlier tour ends when this one starts, or starts when it ends |
| `tt.remaining` | free time left |
| `tt.longest_free` | the longest free stretch of the day, before this tour is in it |

Joint tours read the union of their members' windows and write to all of them.

```yaml
# work_tour_schedule.yaml
unit: tours
alternatives: [tdd]
alternatives_from:
  grid: {start: 5..23, end: start..23}
  columns: {duration: end - start}
utilities:
  - p.duration * alt.duration
  - p.adjacent * tt.adjacent_before
availability: tt.fits
sequence:
  rounds: tour_num                  # first tours for everyone, then second tours
  timetable: person                 # whose windows each choice fills
  carry: [start, end]               # seen by the next round as start_previous, end_previous
  keep: [start, end, duration]      # written to the tours, for the models after this one
```

Without `keep:`, only the choice log and the person's windows know what was chosen: the tours' own columns stay
as they were, and `choicegraph check` says so in a note when tours declares any of them.

Every chooser that the model's `filter:` keeps needs the number that `rounds:` names. The run stops when one has none, and says for how
many it is empty: give them a number, or leave them out with `filter: not isnull(chooser.tour_num)`.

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
