# Vehicles

Both models here can be [fitted to a survey](../../estimation-models.md#vehicles) with `choicegraph estimate`.

`activitysim.initialize_vehicles` is a step the extension ships, listed after auto ownership. It
makes one `vehicles` row for each car a household owns, numbered 1..n by
`vehicle_num` and linked by `vehicles.household`. `activitysim.vehicle_type_choice`
then picks among the project's `vehicle_types` table, one vehicle number per round
(`sequence: {rounds: vehicle_num, keep: [...]}`). Each round's choice is written to
the vehicles row, so household counts such as `count(vehicles, body_type == 'Van')`
see the vehicles picked in earlier rounds, as ActivitySim's preprocessor does. Over 10
runs of 5,000 MTC households, the body, fuel and age shares and the mean age and
operating cost all match ActivitySim within 2 standard errors.

`activitysim.scale_operating_cost` can follow it, as in SANDAG's ABM3. It multiplies every
vehicle's `auto_operating_cost` by one number, so that their mean is the step's
`with: {mean: 32.5}`. The mean is that of every household's vehicles, so a run in
[blocks](../../workers-memory-chunks.md) runs the step, and those before it, on all households together, with
`--workers N` on N processes that add the costs up.

`activitysim.vehicle_allocation` (kind `allocation`) then picks, for each tour, which of
its household's vehicles it uses, or `non_hh_veh` for one from outside the household. It
runs once for each occupancy level in the step's `with: {levels: [1, 2, 3.5]}`, and
writes the chosen vehicle's type (`Car_3_Gas`) to the tours column `vehicle_occup_1`,
`vehicle_occup_2` or `vehicle_occup_3_5`. The MTC spec reads each vehicle's body, fuel,
age and range from households columns that sum over the vehicles by `vehicle_num`
(`body_type_1 ... Range_4`), the way ActivitySim's preprocessor pivots them. On
ActivitySim's own tours and vehicles over 4 seeds, the chosen types, grouped by body,
fuel and age band, match what our probabilities expect at every level (the largest gap is
2.1 standard errors among the cells with variance over 5). In our own runs about 53.5% of
tours borrow a vehicle at each level, against ActivitySim's 53.8%, and the body and fuel
shares differ no more than ActivitySim's own seeds differ from each other. It looks at each tour alone: for no car to be in two places at once, the tour mode choice
[shares them](household-cars.md). ActivitySim's
extended tour mode choice reads these columns. The MTC project's spec does not, and the SANDAG project's reads the operating cost of the vehicle.
