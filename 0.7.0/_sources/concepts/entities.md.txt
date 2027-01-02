# Entities and links

An entity is a table of things that choose or are chosen: households, persons,
tours, trips, vehicles, zones. A link joins a row to a row of another table, so a
spec can read anything the chooser is connected to.

![Trips link to tours, tours to persons, persons to households, and each of them to zones](entities-links.svg)

This page covers what most projects need. Typed columns, checks, links to many
rows and measures are in [Advanced](#advanced).

## Entities

Each package declares the entities it uses in its `entities.yaml`:

```yaml
entities:
  zones:      {key: zone_id, attrs: [parking_cost, is_cbd]}
  households:
    key: hh_id
    attrs: [income, cars]
    as: hh
    derived:
      income_k: clip(income / 1000, 10, 250)
      income_group: where(income_k < 60, 'low', where(income_k < 120, 'mid', 'high'))
  persons:
    key: person_id
    attrs: [age, has_licence, worker]
    as: person
    derived:
      licensed_adult: age >= 17 and has_licence
```

| Key | What it does | Example |
|---|---|---|
| `key` | the column that identifies each row | `hh_id` |
| `attrs` | the stored columns the package reads | `[income, cars]` |
| `derived` | columns computed from a formula or a link path, for columns several models need | `income_k: clip(income / 1000, 10, 250)` |
| `as` | the short name a spec uses for the entity | `hh.income_k` reads the chooser's household |
| `weight` | how many real rows a row stands for; 1 when not declared | a micro population and weighted segments are the same table |

Packages that declare the same entity must agree on its key. Their attributes are
merged.

## Links

A link is declared under the entity that holds it, and points `to:` another entity:

```yaml
entities:
  households:
    key: hh_id
    links:
      home_zone: {to: zones}
  persons:
    key: person_id
    links:
      household: {to: households}
      work_zone: {to: zones, missing: ok}   # only who works has one
  tours:
    key: tour_id
    links:
      person:      {to: persons}
      destination: {to: zones}
  trips:
    key: trip_id
    links:
      tour:        {to: tours}
      origin:      {to: zones}
      destination: {to: zones}
```

Follow links with dots. From a trip:

| Path | Reads |
|---|---|
| `trip.tour.person.age` | the age of the person on the trip's tour |
| `trip.tour.person.household.cars` | that person's household's cars |
| `trip.tour.person.household.home_zone.parking_cost` | parking cost in their home zone |

Name a link after the thing it points to, so a path reads as plain words:
`tour.person.household.cars`. A name only has to be unique within its own entity,
so persons and vehicles can each have a `household`. When two links from one
entity point at the same table, the name says the role (`home_zone`, `work_zone`).
A link to many rows takes a plural (`participants`). A link's name can't clash with
an attribute of its entity, because it reads as a column there.

Every row needs a value for each of its links: a person with an empty household stops the run before the first model,
which names the rows. Write `missing: ok` at a link that may be empty, as `work_zone` above. A link that is empty in
every row counts as one that a model fills in later, except the link that says whose household the row belongs to.

A link may lead back to its own table (`persons.friend`, `tours.parent_tour`): a spec for persons reads `friend.age`
like any other linked column, whichever rows choose together. It reads the stored and derived columns and those a step
made, not the `prepare:` columns of the model.

## Where does this formula go?

A formula can live in three places. Pick by who reads it:

| | `derived:` in `entities.yaml` | `prepare:` in a model YAML | `attributes:` in a model YAML |
|---|---|---|---|
| One value per | row of the entity | chooser, for this model | chooser and alternative |
| Use it when | several models read it | only this model reads it | it differs by alternative |
| Example | `income_k: clip(income / 1000, 10, 250)` | `income_scale: clip(hh.income_k / 100, 0.3, 3.0)` | `time: od[alt].ivt + wait_weight * od[alt].wait` |
| A spec reads it as | `hh.income_k` | `chooser.income_scale` | `time` |

[Prepare](../models/prepare.md) has the longer guide, including Python steps for
bigger data work.

## One state

Every table in a run has one state: no history, no validity years, and no year in
`project.yaml`, specs or formulas. A record that needs an age carries it, as
`persons.age` does above.

## Advanced

You can skip this section on a first read. It covers checking inputs, links to
many rows, how links are stored, and values one package publishes for another.

### What a column holds

`attrs` can be a mapping that says what each column holds. A run then checks the inputs
against it, `check` checks the specs, and `choicegraph tables` describes the tables:

```yaml
entities:
  persons:
    key: person_id
    attrs:
      age:     {type: int, min: 0, max: 120, unit: years}
      ptype:   {codes: {1: full-time worker, 2: part-time worker, 5: retired}}
      worker:  bool                                     # short for {type: bool}
      cdap_activity: {codes: [M, N, H], missing: ok}    # filled in by a model
      region:                                           # no type: not checked
    checks:
      - {that: ptype != 5 or age >= 65, level: warn, says: retirees are 65 or older}
  households:
    key: hh_id
    attrs: {size: {type: int, min: 1}}
    checks:
      - {that: size == count(members), says: a household has as many persons as its size}
```

- **type** is `int`, `float`, `bool` or `str`. A column with neither a type nor codes is
  not checked, so a project can add types one at a time.
- **min** and **max** are the smallest and largest values allowed.
- **codes** lists every value the column may hold, or maps each one to what it means. `check`
  reports a spec or a formula that compares the column with any other value, such as
  `ptype == 9`.
- **missing: ok** allows rows with no value. Without it, a missing value is an error.
- **draw** fills the column with a random number for each row, `{normal: vot}` or `{uniform: name}`
  ([random inputs](../models/inputs.md#random-inputs)).
- **unit** and **description** are for readers.
- **checks** are formulas that every row should meet. They are written like derived
  columns, so they can follow links and count related rows; put quotes around a formula
  that has a comma in it. `level: warn` reports and
  carries on; by default a check stops the run. `level: none` ends a check of the project that yours extends. A row where the formula has no value, because
  it reads a missing one, passes.

[The input checks](../models/inputs.md#input-checks) say when these run and what the
report looks like. When two packages declare the same column, one can leave it
bare; if both say what it holds, they must agree. A project's own file [goes over its
starter's](changing-a-project.md#package-files) instead, key by key.

### Links to many rows

A link to many rows takes `many: true` and a plural name. A tour's participants are
several persons:

```yaml
entities:
  tours:
    key: tour_id
    links:
      participants: {to: persons, many: true}
  vehicles:
    key: vehicle_id
    links:
      household: {to: households, back: vehicles}
```

`back:` names the same rows seen from the target, so a household's derived column
`num_vehicles: count(vehicles)` counts its vehicles.

### Links in Python and storage

Outside an entity's own YAML, a link is called by its entity and name:
`world.link("persons.household", person_ids, household_ids)` in Python. Linking a
source again overwrites its target, and a source needs a row to link from.
Where the entity is already known, a step gives the name alone: `link: work_zone`
on a model step means the chooser's `work_zone`.

A link with one target per source is stored as a column of its entity (the target's key;
empty where the row has none), so a view of the table is the stored table. Removing a
row empties the links that point at it. A link to many rows is stored as pairs of
source and target keys.

### Measures

A package can publish a measure for other packages to read, such as accessibility
by zone and purpose. The travel package declares it publishes `logsum` by zone and
purpose; land use reads it in a utility as `travel.logsum(zone, purpose=work)`.
`check` reports a measure that a package reads but no loaded package publishes.
