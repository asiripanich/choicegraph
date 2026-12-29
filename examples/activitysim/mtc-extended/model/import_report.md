# ActivitySim import report

5338 of 5338 spec and preprocessor rows converted (0 not); 0 models not imported.

## Models

| ActivitySim model | choicegraph step | rows | not converted | note |
|---|---|---|---|---|
| input_checker | - | 0 | 0 | covered: a run checks the input tables before its first step: that the files, the columns and the ids that link them are there. What input_checks.py asks beyond that, such as a range of values, can be written on the column in entities.yaml or under its checks: |
| initialize_proto_population | - | 0 | 0 | covered: the step of compute_disaggregate_accessibility, which copies the made-up households into the zones itself |
| initialize_landuse | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_landuse in the package's entities.yaml) |
| initialize_households | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_households and annotate_persons in the package's entities.yaml) |
| write_data_dictionary | - | 0 | 0 | covered: nothing to run (choicegraph tables describes every table) |
| track_skim_usage | - | 0 | 0 | covered: nothing to run |
| annotate_landuse | - | 13 | 0 | annotate of zones |
| annotate_persons | - | 29 | 0 | annotate of persons |
| annotate_households | - | 22 | 0 | annotate of households |
| annotate_persons_after_hh | - | 2 | 0 | annotate of persons |
| annotate_persons_school | - | 4 | 0 | annotate of persons |
| annotate_persons_workplace | - | 24 | 0 | annotate of persons |
| annotate_households_workplace | - | 1 | 0 | annotate of households |
| annotate_persons_cdap | - | 4 | 0 | annotate of persons |
| annotate_households_cdap | - | 7 | 0 | annotate of households |
| annotate_persons_mtf | - | 6 | 0 | annotate of persons |
| annotate_persons_jtp | - | 1 | 0 | annotate of persons |
| annotate_non_mandatory_destination | - | 2 | 0 | annotate of tours |
| annotate_persons_nmtf | - | 8 | 0 | annotate of persons |
| annotate_non_mandatory_destination | - | 2 | 0 | annotate of tours |
| annotate_tours_tour_mode_choice | - | 8 | 0 | annotate of tours |
| compute_disaggregate_accessibility | activitysim.disaggregate_accessibility | 0 | 0 | a step the extension ships: destination choice logsums of made-up households in each zone, averaged onto the households |
| compute_accessibility | accessibility | 35 | 0 |  |
| school_location | school_location | 20 | 0 | draws its sample by its own spec: school_location_sample.csv has no other term or value |
| workplace_location | workplace_location | 24 | 0 | draws its sample by its own spec: workplace_location_sample.csv has no other term or value |
| auto_ownership_simulate | auto_ownership | 29 | 0 |  |
| vehicle_type_choice | vehicle_type_choice | 209 | 0 |  |
| free_parking | free_parking | 9 | 0 |  |
| cdap_simulate | cdap | 48 | 0 | 133 interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv |
| mandatory_tour_frequency | mandatory_tour_frequency | 100 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_work | 65 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_school | 57 | 0 |  |
| school_escorting | activitysim.school_escort_participants | 0 | 0 | a step the extension ships: the children to escort to school and the adults who could take them, for the run |
| school_escorting | school_escorting_outbound | 266 | 0 |  |
| school_escorting | school_escorting_inbound | 304 | 0 |  |
| school_escorting | school_escorting_outbound_cond | 271 | 0 |  |
| school_escorting | activitysim.school_escort_tours | 0 | 0 | a step the extension ships: the escort bundles, the pure escort tours, and the escorted tours moved to the school hours |
| joint_tour_frequency | joint_tour_frequency | 98 | 0 |  |
| joint_tour_composition | joint_tour_composition | 38 | 0 |  |
| joint_tour_participation | joint_tour_participation | 82 | 0 |  |
| joint_tour_destination | joint_tour_destination | 16 | 0 | draws its sample by its own spec: non_mandatory_tour_destination_sample.csv has no other term or value |
| joint_tour_scheduling | joint_tour_scheduling | 66 | 0 |  |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency | 1696 | 0 |  |
| non_mandatory_tour_destination | non_mandatory_tour_destination | 16 | 0 | draws its sample by its own spec: non_mandatory_tour_destination_sample.csv has no other term or value |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling | 101 | 0 |  |
| vehicle_allocation | vehicle_allocation | 195 | 0 |  |
| tour_mode_choice_simulate | tour_mode_choice | 391 | 0 |  |
| atwork_subtour_frequency | atwork_subtour_frequency | 27 | 0 |  |
| atwork_subtour_destination | atwork_subtour_destination | 16 | 0 | draws its sample by its own spec: atwork_subtour_destination_sample.csv has no other term or value |
| atwork_subtour_scheduling | atwork_subtour_scheduling | 51 | 0 |  |
| atwork_subtour_mode_choice | atwork_subtour_mode_choice | 0 | 0 | uses the spec of tour_mode_choice |
| stop_frequency | stop_frequency | 476 | 0 |  |
| trip_purpose | trip_purpose | 3 | 0 | trip_purpose_probs.csv copied as the table of shares |
| trip_destination | trip_destination | 38 | 0 |  |
| trip_purpose_and_destination | activitysim.trip_purpose_and_destination | 0 | 0 | a step the extension ships: another try for the legs whose stops found no zone; what still fails is dropped |
| trip_scheduling | trip_scheduling | 0 | 0 | trip_scheduling_probs.csv copied as the table of shares |
| trip_mode_choice | trip_mode_choice | 457 | 0 |  |
| annotate_proto_households | - | 1 | 0 | annotate of the made-up households |
| write_trip_matrices | activitysim.write_trip_matrices | 0 | 0 | write_trip_matrices: 5 files of trip matrices, 23 matrices for each period |
| write_tables | activitysim.write_tables | 0 | 0 | write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, final_vehicles, as parquet files |

## What a run writes

The last steps of `package.yaml`, made from the configs:

- write_trip_matrices: 5 files of trip matrices, 23 matrices for each period
- write_tables: checkpoints is not written: the run folder's steps.csv lists the steps
- write_tables: proto_disaggregate_accessibility is not written: the project has no such table
- write_tables: households has no sample_rate, which ActivitySim writes there
- write_tables: tours has no origin, tdd, destination_logsum, which ActivitySim writes there
- write_tables: trips has no destination_logsum, which ActivitySim writes there
- write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, final_vehicles, as parquet files
- summaries: households_count, persons_count, tours_count, trips_count, person_tours, person_trips, trips_by_mode_count, trips_by_purpose_count, trip_purpose_by_time_of_day, tour_mode_to_trip_mode, persons_by_home_zone, persons_by_work_zone (those of the MTC starter whose columns the project has)

## Constants

69 named constants made in `constants.yaml` (a spec reads `c.name`); 16 renamed because model yamls give the name different values; 39 left as plain values.

Renamed (`<name>_<model yaml>`):

- `walkThresh` in tour_mode_choice.yaml is `c.walkThresh_tour_mode_choice`
- `walkThresh` in trip_mode_choice.yaml is `c.walkThresh_trip_mode_choice`
- `ivt_exp_multiplier` in tour_mode_choice.yaml is `c.ivt_exp_multiplier_tour_mode_choice`
- `ivt_exp_multiplier` in trip_mode_choice.yaml is `c.ivt_exp_multiplier_trip_mode_choice`
- `ivt_com_multiplier` in tour_mode_choice.yaml is `c.ivt_com_multiplier_tour_mode_choice`
- `ivt_com_multiplier` in trip_mode_choice.yaml is `c.ivt_com_multiplier_trip_mode_choice`
- `walktimelong_multiplier` in tour_mode_choice.yaml is `c.walktimelong_multiplier_tour_mode_choice`
- `walktimelong_multiplier` in trip_mode_choice.yaml is `c.walktimelong_multiplier_trip_mode_choice`
- `biketimelong_multiplier` in tour_mode_choice.yaml is `c.biketimelong_multiplier_tour_mode_choice`
- `biketimelong_multiplier` in trip_mode_choice.yaml is `c.biketimelong_multiplier_trip_mode_choice`
- `xfers_wlk_multiplier` in tour_mode_choice.yaml is `c.xfers_wlk_multiplier_tour_mode_choice`
- `xfers_wlk_multiplier` in trip_mode_choice.yaml is `c.xfers_wlk_multiplier_trip_mode_choice`
- `xfers_drv_multiplier` in tour_mode_choice.yaml is `c.xfers_drv_multiplier_tour_mode_choice`
- `xfers_drv_multiplier` in trip_mode_choice.yaml is `c.xfers_drv_multiplier_trip_mode_choice`
- `density_index_multiplier` in tour_mode_choice.yaml is `c.density_index_multiplier_tour_mode_choice`
- `density_index_multiplier` in trip_mode_choice.yaml is `c.density_index_multiplier_trip_mode_choice`

Written as plain numbers:

- no imported model reads it: `longWalk`, `maxCbdAreaTypeThresh`, `indivTour`, `upperEA`, `upperAM`, `upperMD`, `upperPM`, `ID_SAN_MATEO`, `ID_CONTRA_COSTA`, `FULL`, `PART`, `UNIVERSITY`, `NONWORK`, `RETIRED`, `DRIVING`, `SCHOOL`, `PRESCHOOL`, `OCC_SHARED2`, `OCC_SHARED3`
- tables indexed by a computed value, not a column: `Taxi_waitTime_mean`, `Taxi_waitTime_sd`, `TNC_single_waitTime_mean`, `TNC_single_waitTime_sd`, `TNC_shared_waitTime_mean`, `TNC_shared_waitTime_sd`
- only compared with ==, != or in: `I_WALK_MODE`, `I_BIKE_MODE`, `ID_SAN_FRANCISCO`, `ID_SANTA_CLARA`, `ID_ALAMEDA`, `ID_SOLANO`, `ID_NAPA`, `ID_SONOMA`, `ID_MARIN`
- read by the accessibility step, which does not read constants.yaml yet: `dispersion_parameter_automobile`, `dispersion_parameter_transit`, `dispersion_parameter_walk`, `maximum_walk_distance`, `out_of_vehicle_time_weight`

## Shared and fixed coefficients

ActivitySim reads one coefficient in many cells and holds some fixed (`constrain`). The import copies
a value into each cell, so each model also gets `<model>.parameters.yaml`: a `parameters:` entry that
ties the cells of each free coefficient, and a `fixed:` list. An estimation reads it.

| model | free coefficients | cells they fill | cells fixed |
|---|---|---|---|
| school_location | 18 | 20 | 8 |
| workplace_location | 32 | 32 | 0 |
| auto_ownership | 57 | 96 | 16 |
| vehicle_type_choice | 187 | 187 | 0 |
| free_parking | 8 | 8 | 0 |
| cdap | 165 | 165 | 0 |
| mandatory_tour_frequency | 51 | 144 | 0 |
| mandatory_tour_scheduling_work | 58 | 58 | 5 |
| mandatory_tour_scheduling_school | 51 | 51 | 4 |
| school_escorting_outbound | 38 | 38 | 0 |
| school_escorting_inbound | 39 | 39 | 0 |
| school_escorting_outbound_cond | 39 | 39 | 0 |
| joint_tour_frequency | 75 | 404 | 1 |
| joint_tour_composition | 30 | 30 | 0 |
| joint_tour_participation | 45 | 45 | 13 |
| joint_tour_destination | 32 | 43 | 24 |
| joint_tour_scheduling | 54 | 54 | 4 |
| non_mandatory_tour_frequency | 629 | 629 | 1035 |
| non_mandatory_tour_destination | 32 | 43 | 24 |
| non_mandatory_tour_scheduling | 75 | 75 | 13 |
| vehicle_allocation | 44 | 164 | 0 |
| tour_mode_choice | 279 | 1711 | 158 |
| atwork_subtour_frequency | 98 | 98 | 34 |
| atwork_subtour_destination | 8 | 8 | 2 |
| atwork_subtour_scheduling | 45 | 45 | 4 |
| stop_frequency | 268 | 2477 | 6873 |
| trip_destination | 45 | 59 | 91 |
| trip_mode_choice | 264 | 1201 | 204 |

joint_tour_destination and non_mandatory_tour_destination read the same files in ActivitySim (non_mandatory_tour_destination.csv, non_mandatory_tour_destination_coefficients.csv), so the
coefficients in them are one set of numbers. Here each model has its own copy, and an estimation of
one leaves the other as it was. To keep a coefficient one number, list the models in estimation.yaml
and name them in one entry of its `parameters:`: `- rows: {joint_tour_destination: NAME, non_mandatory_tour_destination: NAME}`.

## Notes

- households_sample_size is 100: `choicegraph run --sample 100` draws a sample, or sample: in project.yaml; without it a run has every household
- households.home_zone_id: recode_columns 'land_use.zone_id' is not applied; the ids are read as they are in the file
- zones.zone_id: recode_columns 'zero-based' is not applied; the ids are read as they are in the file
- households.csv, persons.csv, land_use.csv: not in the data folder next to the configs, where the import looks for columns with empty cells, with fractions and with true and false. For an empty cell `x != 5` is true in ActivitySim, and here a blank unless a row of the configs tests or fills the column (`x.isna()`, `x.fillna(0)`). `x.astype(int)` keeps the fraction of a column that has some, and two columns of true and false that a row adds up are counted. If your files have such columns, put them there and import again
- school_escorting: a chauffeur can be given a trip of their own to a school that ends before they pick up another child on the way home from work. The run then stops at non_mandatory_tour_scheduling, which finds no free hours for that trip (one household in the whole of the MTC region). The last 12 clauses of `availability:` in the MTC starter's school_escorting_inbound.yaml prevent it, and ActivitySim has no such rule
- school_escorting: `pref_depart_time_school1 * c.mins_per_time_bin` overflows in ActivitySim, which keeps a tour's hours in one byte: 8 * 60 reads as -32. It decides whether a household can make a second trip to a school. The import keeps it, so that the project chooses what ActivitySim does. To mend it, write `pref_depart_time_school1 * c.mins_per_time_bin` for `(pref_depart_time_school1 * c.mins_per_time_bin + 128) % 256 - 128` in the three models' prepare:
- stop_frequency_annotate_tours_preprocessor.csv, num_hh_shop_tours, num_hh_maint_tours: ActivitySim counts by household_id here, and then looks the count up by the person's id, which is another household's number. The import reads the count of the person's own household
- trip_purpose_probs.csv has no rows for some pairs of primary_purpose and person_type: atwork with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; school with PTYPE_FULL, PTYPE_NONWORK, PTYPE_PART, PTYPE_RETIRED, PTYPE_UNIVERSITY; univ with PTYPE_DRIVING, PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; work with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL. A run that meets such a trip stops, and so does ActivitySim. If yours does, copy the rows of a pair that is near it in trip_purpose_probs.csv, with the pair's own values in primary_purpose and person_type
- trip_mode_choice_annotate_trips_preprocessor.csv, num_escortees: ActivitySim counts 1 also for a text without any id (Python splits '' into one part), so it does
- the app draws a trip as long as it takes by car, or on foot or by bike at 3 and 12 miles an hour; one by public transport takes longer than that (`minutes` of trips in entities.yaml)
- trip_destination.csv, line 6: a # that is not in quotes ends the row, for ActivitySim too, so the cells after it are not read

## Unavailable (-999) made availability

ActivitySim marks a choice unavailable with -999. Each row below became an `availability:` rule, so the
-999 is no longer a term. A coefficient that is -999 only in the segments listed makes the choice
unavailable there. If a -999 here is a value you calibrate (SANDAG's coef_av_target_share), put the
term back as a coefficient.

| model | file | row | alternative | coefficient or value | segments |
|---|---|---|---|---|---|
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Non-working adult alternative-specific constants | M | coef_UNAVAILABLE | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Retired alternative-specific constants | M | coef_UNAVAILABLE | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_ft | school2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pt | school2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_non_working_adult | school2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_non_working_adult | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_retired | school2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_retired | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_driving_age_child | work1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_driving_age_child | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pre_driving_age_student | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pre_driving_age_student | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pre_driving_age_not_in_school | work1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pre_driving_age_not_in_school | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pre_driving_age_not_in_school | school2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_pre_driving_age_not_in_school | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_work_tours_no_usual_work_location | work1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_work_tours_no_usual_work_location | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_work_tours_no_usual_work_location | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_school_tours_no_usual_school_location | school1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_school_tours_no_usual_school_location | school2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_availability_school_tours_no_usual_school_location | work_and_school | coef_unavailable | all |
| school_escorting | school_escorting_outbound.csv | util_one_child_to_school | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_two_children_to_school | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_one_potential_chauffeur | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_two_potential_chauffeurs | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_cdap_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_cdap_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_cdap_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_cdap_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_cdap_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_cdap_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_sync_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_sync_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_sync_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_sync_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_sync_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_rs_sync_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_cdap_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_cdap_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_cdap_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_cdap_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_cdap_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_cdap_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_sync_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_sync_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_sync_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_sync_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_sync_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_sync_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_bundle_child_1and2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_bundle_child_1and3 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_bundle_child_2and3 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_mult_bundles_outbound1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_mult_bundles_outbound2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_during_mand_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_during_mand_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_during_mand_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_during_mand_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_during_mand_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_avail_pe_during_mand_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_child1_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_child2_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound.csv | util_child3_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_one_child_to_school | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_two_children_to_school | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_one_potential_chauffeur | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_two_potential_chauffeurs | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_cdap_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_cdap_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_cdap_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_cdap_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_cdap_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_cdap_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_sync_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_sync_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_sync_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_sync_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_sync_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_rs_sync_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_cdap_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_cdap_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_cdap_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_cdap_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_cdap_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_cdap_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_sync_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_sync_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_sync_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_sync_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_sync_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_sync_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_bundle_child_1and2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_bundle_child_1and3 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_bundle_child_2and3 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_mult_bundles_outbound1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_mult_bundles_outbound2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_time_span11 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_time_span12 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_time_span13 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_time_span21 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_time_span22 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_time_span23 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_during_mand_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_during_mand_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_during_mand_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_during_mand_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_during_mand_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_avail_pe_during_mand_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_child1_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_child2_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_inbound.csv | util_child3_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_one_child_to_school | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_two_children_to_school | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_one_potential_chauffeur | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_two_potential_chauffeurs | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_cdap_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_cdap_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_cdap_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_cdap_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_cdap_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_cdap_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_sync_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_sync_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_sync_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_sync_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_sync_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_rs_sync_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_cdap_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_cdap_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_cdap_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_cdap_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_cdap_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_cdap_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_sync_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_sync_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_sync_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_sync_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_sync_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_sync_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_bundle_child_1and2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_bundle_child_1and3 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_bundle_child_2and3 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_mult_bundles_outbound1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_mult_bundles_outbound2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_during_mand_child1_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_during_mand_child1_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_during_mand_child2_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_during_mand_child2_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_during_mand_child3_chauf1 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_avail_pe_during_mand_child3_chauf2 | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_child1_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_child2_dist_pe | alt | coef_unavail | all |
| school_escorting | school_escorting_outbound_cond.csv | util_child3_dist_pe | alt | coef_unavail | all |
| joint_tour_composition | joint_tour_composition.csv | util_two_acive_adults | adults | coef_unavailable | all |
| joint_tour_composition | joint_tour_composition.csv | util_two_active_children | children | coef_unavailable | all |
| joint_tour_composition | joint_tour_composition.csv | util_travel_active_adult | mixed | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_adults_are_prohibited_in_participating_in_child_only_tours | participate | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_children_are_prohibited_in_participating_in_adult_only_tours | participate | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_persons_with_home_activity_patterns_are_prohibilted_from_participating | participate | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_if_only_two_available_adults_both_must_participate_in_adult_only_tour | not_participate | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_if_only_one_available_adult_traveler_must_participate_in_mixed_tour | not_participate | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_if_only_two_available_children_both_must_participate_in_child_only_tour | not_participate | coef_unavailable | all |
| joint_tour_participation | joint_tour_participation.csv | util_if_only_one_available_child_traveler_must_participate_in_mixed_tour | not_participate | coef_unavailable | all |
| joint_tour_scheduling | tour_scheduling_joint.csv | util_subsequent_tour_must_start_after_previous_tour_for_this_purpose_ends | alt | coef_unavailable | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_FULL | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_FULL | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_PART | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_5 | PTYPE_PART | coef_total_number_of_tours_is_5 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_PART | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_5_plus | PTYPE_PART | coef_number_of_joint_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_UNIVERSITY | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_5 | PTYPE_UNIVERSITY | coef_total_number_of_tours_is_5 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_UNIVERSITY | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_4 | PTYPE_UNIVERSITY | coef_number_of_mandatory_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_5_plus | PTYPE_UNIVERSITY | coef_number_of_mandatory_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_4 | PTYPE_UNIVERSITY | coef_number_of_joint_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_5_plus | PTYPE_UNIVERSITY | coef_number_of_joint_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_NONWORK | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_5 | PTYPE_NONWORK | coef_total_number_of_tours_is_5 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_NONWORK | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_4 | PTYPE_NONWORK | coef_number_of_mandatory_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_5_plus | PTYPE_NONWORK | coef_number_of_mandatory_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_RETIRED | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_RETIRED | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_4 | PTYPE_RETIRED | coef_number_of_mandatory_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_5_plus | PTYPE_RETIRED | coef_number_of_mandatory_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_4 | PTYPE_RETIRED | coef_number_of_joint_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_5_plus | PTYPE_RETIRED | coef_number_of_joint_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_DRIVING | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_4 | PTYPE_DRIVING | coef_total_number_of_tours_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_5 | PTYPE_DRIVING | coef_total_number_of_tours_is_5 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_DRIVING | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_4 | PTYPE_DRIVING | coef_number_of_mandatory_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_5_plus | PTYPE_DRIVING | coef_number_of_mandatory_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_4 | PTYPE_DRIVING | coef_number_of_joint_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_5_plus | PTYPE_DRIVING | coef_number_of_joint_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_SCHOOL | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_4 | PTYPE_SCHOOL | coef_total_number_of_tours_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_5 | PTYPE_SCHOOL | coef_total_number_of_tours_is_5 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_SCHOOL | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_4 | PTYPE_SCHOOL | coef_number_of_mandatory_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_mandatory_tours_and_tour_frequency_is_5_plus | PTYPE_SCHOOL | coef_number_of_mandatory_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_3 | PTYPE_SCHOOL | coef_number_of_joint_tours_and_tour_frequency_is_3 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_4 | PTYPE_SCHOOL | coef_number_of_joint_tours_and_tour_frequency_is_4 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_number_of_joint_tours_and_tour_frequency_is_5_plus | PTYPE_SCHOOL | coef_number_of_joint_tours_and_tour_frequency_is_5_plus | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_0_no_prior_tours | PTYPE_PRESCHOOL | coef_total_number_of_tours_is_0_no_prior_tours | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_5 | PTYPE_PRESCHOOL | coef_total_number_of_tours_is_5 | all |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency.csv | util_total_number_of_tours_is_6_plus | PTYPE_PRESCHOOL | coef_total_number_of_tours_is_6_plus | all |
| non_mandatory_tour_scheduling | tour_scheduling_nonmandatory.csv | util_subsequent_tour_must_start_after_previous_tour_for_this_purpose_ends | alt | coef_subsequent_tour_must_start_after_previous_tour_for_this_purpose_ends | all |
| non_mandatory_tour_scheduling | tour_scheduling_nonmandatory.csv | util_outbound_school_escort_tour_start | alt | coef_unavailable | all |
| non_mandatory_tour_scheduling | tour_scheduling_nonmandatory.csv | util_outbound_school_escort_tour_next_start | alt | coef_unavailable | all |
| non_mandatory_tour_scheduling | tour_scheduling_nonmandatory.csv | util_inbound_school_escort_tour_end | alt | coef_unavailable | all |
| vehicle_allocation | vehicle_allocation.csv | util_alt1_unavail | veh_num1 | coef_unavail | all |
| vehicle_allocation | vehicle_allocation.csv | util_alt2_unavail | veh_num2 | coef_unavail | all |
| vehicle_allocation | vehicle_allocation.csv | util_alt3_unavail | veh_num3 | coef_unavail | all |
| vehicle_allocation | vehicle_allocation.csv | util_alt4_unavail | veh_num4 | coef_unavail | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEFREE_Unavailable | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_for_zero_auto_households | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_for_persons_less_than_16 | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_for_joint_tours | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_if_didn't_drive_to_work | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEPAY_Unavailable | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_for_zero_auto_households | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_for_persons_less_than_16 | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_for_joint_tours | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_if_didn't_drive_to_work | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2FREE_Unavailable | SHARED2FREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2FREE_Unavailable_based_on_party_size | SHARED2FREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2PAY_Unavailable | SHARED2PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2PAY_Unavailable_based_on_party_size | SHARED2PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED3FREE_Unavailable | SHARED3FREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED3PAY_Unavailable | SHARED3PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_BIKE_Unavailable_if_didn't_bike_to_work | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_LOC_Unavailable | WALK_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_LRF_Unavailable | WALK_LRF | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_EXP_Unavailable | WALK_EXP | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_HVY_Unavailable | WALK_HVY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_COM_Unavailable | WALK_COM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_LOC_Unavailable | DRIVE_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_LOC_Unavailable_for_zero_auto_households | DRIVE_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_LOC_Unavailable_for_persons_less_than_16 | DRIVE_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_LRF_Unavailable | DRIVE_LRF | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_LRF_Unavailable_for_zero_auto_households | DRIVE_LRF | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_LRF_Unavailable_for_persons_less_than_16 | DRIVE_LRF | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_EXP_Unavailable | DRIVE_EXP | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_EXP_Unavailable_for_zero_auto_households | DRIVE_EXP | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_EXP_Unavailable_for_persons_less_than_16 | DRIVE_EXP | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_HVY_Unavailable | DRIVE_HVY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_HVY_Unavailable_for_zero_auto_households | DRIVE_HVY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_HVY_Unavailable_for_persons_less_than_16 | DRIVE_HVY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_COM_Unavailable | DRIVE_COM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_COM_Unavailable_for_zero_auto_households | DRIVE_COM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVE_COM_Unavailable_for_persons_less_than_16 | DRIVE_COM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_to_Transit_Auto_sufficient | DRIVE_LOC | drive_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_to_Transit_Auto_sufficient | DRIVE_LRF | drive_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_to_Transit_Auto_sufficient | DRIVE_EXP | drive_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_to_Transit_Auto_sufficient | DRIVE_HVY | drive_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_to_Transit_Auto_sufficient | DRIVE_COM | drive_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Walk_not_available_for_long_distances | WALK | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Bike_not_available_for_long_distances | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_alone_not_available_for_escort_tours | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_Drive_alone_not_available_for_escort_tours | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_one_or_more_school_escort | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_one_or_more_school_escort | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_two_or_more_school_escort | SHARED2FREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_two_or_more_school_escort | SHARED2PAY | -999 | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 1out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 2out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 3out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_to_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 0out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 0out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 0out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_work.csv | util_no_stops_from_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 1out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 2out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 3out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_to_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 0out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 0out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 0out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_school.csv | util_no_stops_from_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 1out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 2out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 3out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_to_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 0out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 0out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 0out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_univ.csv | util_no_stops_from_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_social.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_shopping.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_eatout.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 1out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 2out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 3out_0in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_to_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 0out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 0out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 0out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 1out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 1out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 1out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 2out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 2out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 2out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 3out_1in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 3out_2in | coef_unavail | all |
| stop_frequency | stop_frequency_escort.csv | util_no_stops_from_school_escorting | 3out_3in | coef_unavail | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othmaint.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 0out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 1out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 2out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_0in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_1in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_2in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 3out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| stop_frequency | stop_frequency_othdiscr.csv | util_no_stops_if_tour_mode_is_drivetransit | 4out_3in | coef_no_stops_if_tour_mode_is_drivetransit | all |
| trip_destination | trip_destination_sample.csv | Not available if walk tour not within walking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | Not available if walk tour not within walking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | Not available if bike tour not within biking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | Not available if bike tour not within biking distance | zone | -999 | all |
| trip_destination | trip_destination.csv | util_stop_not_accessible_by_this_tour_mode | zone | coef_UNAVAILABLE | all |
| trip_destination | trip_destination.csv | util_dest_not_accessible_by_this_tour_mode | zone | coef_UNAVAILABLE | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEFREE_Unavailable | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_for_zero_auto_households | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_for_persons_less_than_16 | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_for_joint_tours | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEFREE_Unavailable_if_didn't_drive_to_work | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEPAY_Unavailable | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_for_zero_auto_households | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_for_persons_less_than_16 | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_for_joint_tours | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONEPAY_Unavailable_if_didn't_drive_to_work | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2FREE_Unavailable | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2FREE_Unavailable_based_on_party_size | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2PAY_Unavailable | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2PAY_Unavailable_based_on_party_size | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3FREE_Unavailable | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3PAY_Unavailable | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_BIKE_Unavailable_if_didn't_bike_to_work | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_LOC_Unavailable | WALK_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_LRF_Unavailable | WALK_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_EXP_Unavailable | WALK_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_HVY_Unavailable | WALK_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_COM_Unavailable | WALK_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LOC_Unavailable_for_zero_auto_households | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LOC_Unavailable_for_persons_less_than_16 | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LOC_outbound_Unavailable | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LOC_inbound_Unavailable | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LRF_Unavailable_for_zero_auto_households | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LRF_Unavailable_for_persons_less_than_16 | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LRF_outbound_Unavailable | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_LRF_inbound_Unavailable | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_EXP_Unavailable_for_zero_auto_households | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_EXP_Unavailable_for_persons_less_than_16 | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_EXP_outbound_Unavailable | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_EXP_inbound_Unavailable | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_HVY_Unavailable_for_zero_auto_households | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_HVY_Unavailable_for_persons_less_than_16 | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_HVY_outbound_Unavailable | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_HVY_inbound_Unavailable | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_COM_Unavailable_for_zero_auto_households | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_COM_Unavailable_for_persons_less_than_16 | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_COM_outbound_Unavailable | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVE_COM_inbound_Unavailable | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | WALK_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | WALK_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | WALK_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | WALK_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | WALK_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_auto | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | WALK_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | WALK_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | WALK_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | WALK_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | WALK_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | WALK_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | WALK_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | WALK_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | WALK_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | WALK_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_bike | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_walk_transit | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | WALK_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | WALK_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | WALK_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | WALK_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_drive_transit | WALK_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVE_LOC | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVE_LRF | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVE_EXP | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVE_HVY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_tour_mode_is_ride_hail | DRIVE_COM | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_Alone_tour_mode_ASC_shared_ride_2_df_is_indiv | SHARED2FREE | sov_ASC_sr2 | atwork, eatout, othdiscr, othmaint, school, shopping, social, univ, work |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_Alone_tour_mode_ASC_shared_ride_2_df_is_indiv | SHARED2PAY | sov_ASC_sr2 | atwork, eatout, othdiscr, othmaint, school, shopping, social, univ, work |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_Alone_tour_mode_ASC_shared_ride_3_plus | SHARED3FREE | sov_ASC_sr3p | atwork, eatout, othdiscr, othmaint, school, shopping, social, univ, work |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_Alone_tour_mode_ASC_shared_ride_3_plus | SHARED3PAY | sov_ASC_sr3p | atwork, eatout, othdiscr, othmaint, school, shopping, social, univ, work |
| trip_mode_choice | trip_mode_choice.csv | util_Shared_Ride_2_tour_mode_ASC_shared_ride_3_plus | SHARED3FREE | sr2_ASC_sr3p | all |
| trip_mode_choice | trip_mode_choice.csv | util_Shared_Ride_2_tour_mode_ASC_shared_ride_3_plus | SHARED3PAY | sr2_ASC_sr3p | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_not_available_for_long_distances | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_not_available_for_long_distances | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_one_or_more_school_escort | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_one_or_more_school_escort | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_two_or_more_school_escort | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | util_two_or_more_school_escort | SHARED2PAY | -999 | all |
