# What changed since the last release

Each pull request that changes something for a user adds **one file of its own** here, `short-name.md`, and never writes in `CHANGELOG.md`. So two
pull requests never change the same lines. It reads as a piece of the changelog:

```markdown
### Scenarios

- **A scenario can change one trip purpose.** What a user can do now, in a sentence or two ([One purpose](docs/scenarios.md#one-purpose)).
```

- The heading is a section of the changelog: `### Results that change`, `### Repairs`, or the part of choicegraph, such as `### The app`. A file can have several.
- Links start at the root of the repository, as in `CHANGELOG.md`.

A main feature also gets a file `docs/whats-new/next-short-name.md`, which starts with its own `## Heading`. Its links start at `docs/whats-new/`.

The docs of `main` show all of it under [What's new](https://cg.amarin.dev/dev/whats-new/). At a release,
`python scripts/changes.py release X.Y.Z` moves it into `CHANGELOG.md` and `docs/whats-new/X.Y.md`.
