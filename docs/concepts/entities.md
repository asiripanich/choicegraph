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
zone, a firm's building.

```yaml
links:
  household:    {from: persons, to: households, dated: true}
  home_zone:    {from: households, to: zones, dated: true}
  work_zone:    {from: persons, to: zones, dated: true}
  person:       {from: tours, to: persons}
  participants: {from: tours, to: persons, many: true}
```

Name a link after the thing it points to, so a path reads as plain words:
`tour.person.household.cars`. When two links point at the same table, the name
says the role (`home_zone`, `work_zone`). A link to many rows takes a plural
(`participants`). A link's name can't clash with an attribute of the entity it
starts from, because it reads as a column there.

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
