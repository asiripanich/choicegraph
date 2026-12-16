# Micro and fractional runs

The same specs run two ways.

## Micro simulation

Each chooser is one row, and each chooser draws one option. Random numbers come from keyed streams: a draw depends
on the seed, the step, the chooser's key and an index, not on the order rows are
processed. So a chooser whose options didn't change makes the same choice in every
scenario, and differences between scenarios are the policy, not noise.

## Fractional runs

Each chooser row is a weighted segment, such as a group of similar households.
Instead of drawing one option, the row receives the probability of every option.
A later model can split each row into one row per option (weight times
probability), take an expected value, or sum weight times probability by zone into
matrices.

```console
$ choicegraph run tests/data/city --packages travel --mode fractional --option segment_size=50
```

The log then holds one row per chooser and option, and `shares()` gives the same
kind of table as a micro run.

## Choosing between them

| | micro | fractional |
|---|---|---|
| chooser rows | individuals | weighted segments |
| outcome per row | one option | a probability per option |
| models that change what later choices see (scheduling, group choices) | yes | no |
| random noise between scenarios | removed by keyed draws | none |

Scheduling and group choices such as daily activity patterns change what the next
choice sees, so they run as micro simulation.
