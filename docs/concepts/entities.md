# Entities, links and time

## Entities

An entity is a table of things that choose or are chosen: households, persons,
tours, zones, firms, buildings. Each package declares the entities it uses in its
`entities.yaml`:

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
    attrs: [birth_year, has_licence, worker]
    as: person
    derived:
      age: year - birth_year
      licensed_adult: age >= 17 and has_licence
```

- **key** names the column that identifies each row.
- **attrs** lists the stored columns the package reads.
- **derived** columns are formulas, or link paths such as
  `person.household.home_zone`. Use them for columns several models need.
- **as** is the short name a spec uses for the entity, so `hh.income_k` reads the
  chooser's household.
- **weight**: every row has a weight, 1 when the entity doesn't declare one. A micro
  population and a set of weighted segments are the same table.

Packages that declare the same entity must agree on its key. Their attributes are
merged.

## Links

A link joins one entity to another: a person's household, a household's home
zone, a firm's building. It is declared under the entity that holds it:

```yaml
entities:
  households:
    key: hh_id
    links:
      home_zone: {to: zones, dated: true}
  persons:
    key: person_id
    links:
      household: {to: households, dated: true}
      work_zone: {to: zones, dated: true}
  vehicles:
    key: vehicle_id
    links:
      household: {to: households, back: vehicles}
  tours:
    key: tour_id
    links:
      person:       {to: persons}
      participants: {to: persons, many: true}
```

Name a link after the thing it points to, so a path reads as plain words:
`tour.person.household.cars`. A name only has to be unique within its own entity,
so persons and vehicles can each have a `household`. When two links from one
entity point at the same table, the name says the role (`home_zone`, `work_zone`).
A link to many rows takes a plural (`participants`). A link's name can't clash with
an attribute of its entity, because it reads as a column there.

Outside an entity's own YAML, a link is called by its entity and name:
`world.link("persons.household", person_ids, household_ids, year)` in Python.
Where the entity is already known, a step gives the name alone: `link: work_zone`
on a model step means the chooser's `work_zone`.

A link with one target per source reads as a column in a snapshot.

## Time is a column

Entity rows and links are versions, each valid from one year to another.
`world.snapshot(2031)` is the world as of 2031. A move closes one link and opens
another; a rent rise adds a new version of the building row. Only changed rows
are stored, so a 15-year run stays close to the size of one year. In the example
city, the world for 3,000 households and 2,000 firms after 2026 to 2040 takes
under 3 MB.

A link marked `dated: true` can change over time. A link without it is fixed for
the life of its source row, such as the person who made a tour.

## Measures

A package can publish a measure for other packages to read, such as accessibility
by zone and purpose. The travel package declares it publishes `logsum` by zone and
purpose; land use reads it in a utility as `travel.logsum(zone, purpose=work)`.
`lint` reports a measure that a package reads but no loaded package publishes.
