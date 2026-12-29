# ActivitySim import report

4943 of 4943 spec and preprocessor rows converted (0 not); 0 models not imported.

## Models

| ActivitySim model | choicegraph step | rows | not converted | note |
|---|---|---|---|---|
| initialize_landuse | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_landuse in the package's entities.yaml) |
| initialize_households | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_households and annotate_persons in the package's entities.yaml) |
| write_data_dictionary | - | 0 | 0 | covered: nothing to run (choicegraph tables describes every table) |
| track_skim_usage | - | 0 | 0 | covered: nothing to run |
| annotate_landuse | - | 7 | 0 | annotate of zones |
| annotate_persons | - | 64 | 0 | annotate of persons |
| annotate_households | - | 33 | 0 | annotate of households |
| annotate_persons_after_hh | - | 20 | 0 | annotate of persons |
| annotate_persons_school | - | 4 | 0 | annotate of persons |
| annotate_persons_workplace | - | 24 | 0 | annotate of persons |
| annotate_households_workplace | - | 1 | 0 | annotate of households |
| annotate_persons_cdap | - | 4 | 0 | annotate of persons |
| annotate_households_cdap | - | 7 | 0 | annotate of households |
| annotate_persons_mtf | - | 8 | 0 | annotate of persons |
| annotate_persons_jtp | - | 1 | 0 | annotate of persons |
| annotate_persons_nmtf | - | 13 | 0 | annotate of persons |
| compute_accessibility | accessibility | 35 | 0 |  |
| school_location | school_location | 37 | 0 | draws its sample by its own spec: school_location_sample.csv has no other term or value |
| workplace_location | workplace_location | 35 | 0 | draws its sample by its own spec: workplace_location_sample.csv has no other term or value |
| work_from_home | work_from_home | 16 | 0 |  |
| transit_pass_subsidy | transit_pass_subsidy | 6 | 0 |  |
| transit_pass_ownership | transit_pass_ownership | 13 | 0 |  |
| auto_ownership_simulate | auto_ownership | 24 | 0 |  |
| free_parking | free_parking | 5 | 0 |  |
| telecommute_frequency | telecommute_frequency | 16 | 0 |  |
| cdap_simulate | cdap | 57 | 0 | 133 interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv |
| mandatory_tour_frequency | mandatory_tour_frequency | 100 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_work | 87 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_school | 60 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_univ | 43 | 0 |  |
| joint_tour_frequency | joint_tour_frequency | 99 | 0 |  |
| joint_tour_composition | joint_tour_composition | 38 | 0 |  |
| joint_tour_participation | joint_tour_participation | 82 | 0 |  |
| joint_tour_destination | joint_tour_destination | 30 | 0 | draws its sample by its own spec: joint_tour_destination_sample.csv has no other term or value |
| joint_tour_scheduling | joint_tour_scheduling | 306 | 0 |  |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency | 1792 | 0 |  |
| non_mandatory_tour_destination | non_mandatory_tour_destination | 38 | 0 | draws its sample by its own spec: non_mandatory_tour_destination_sample.csv has no other term or value |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_escort | 73 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_shopping | 54 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_othmaint | 54 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_othdiscr | 54 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_eatout | 60 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_social | 53 | 0 |  |
| tour_mode_choice_simulate | tour_mode_choice | 374 | 0 |  |
| atwork_subtour_frequency | atwork_subtour_frequency | 27 | 0 |  |
| atwork_subtour_destination | atwork_subtour_destination | 32 | 0 | draws its sample by its own spec: atwork_subtour_destination_sample.csv has no other term or value |
| atwork_subtour_scheduling | atwork_subtour_scheduling | 44 | 0 |  |
| atwork_subtour_mode_choice | atwork_subtour_mode_choice | 0 | 0 | uses the spec of tour_mode_choice |
| stop_frequency | stop_frequency | 472 | 0 |  |
| trip_purpose | trip_purpose | 3 | 0 | trip_purpose_probs.csv copied as the table of shares |
| trip_destination | trip_destination | 33 | 0 |  |
| trip_purpose_and_destination | activitysim.trip_purpose_and_destination | 0 | 0 | a step the extension ships: another try for the legs whose stops found no zone; what still fails is dropped |
| trip_scheduling | trip_scheduling | 0 | 0 | trip_scheduling_probs.csv copied as the table of shares |
| trip_mode_choice | trip_mode_choice | 505 | 0 |  |
| write_trip_matrices | activitysim.write_trip_matrices | 0 | 0 | write_trip_matrices: 16 files of trip matrices, 24 matrices for each period |
| write_tables | activitysim.write_tables | 0 | 0 | write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, as parquet files |

## What a run writes

The last steps of `package.yaml`, made from the configs:

- write_trip_matrices: 16 files of trip matrices, 24 matrices for each period
- write_tables: checkpoints is not written: the run folder's steps.csv lists the steps
- write_tables: households has no sample_rate, which ActivitySim writes there
- write_tables: tours has no origin, tdd, destination_logsum, which ActivitySim writes there
- write_tables: trips has no destination_logsum, which ActivitySim writes there
- write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, as parquet files
- summaries: households_count, persons_count, tours_count, trips_count, person_tours, person_trips, trips_by_mode_count, trips_by_purpose_count, trip_purpose_by_time_of_day, tour_mode_to_trip_mode, persons_by_home_zone, persons_by_work_zone (those of the MTC starter whose columns the project has)

## Constants

12 named constants made in `constants.yaml` (a spec reads `c.name`); 1 renamed because model yamls give the name different values; 32 left as plain values.

Renamed (`<name>_<model yaml>`):

- `walkThresh` in trip_mode_choice.yaml is `c.walkThresh_trip_mode_choice`

Written as plain numbers:

- read by the accessibility step, which does not read constants.yaml yet: `dispersion_parameter_automobile`, `dispersion_parameter_transit`, `dispersion_parameter_walk`, `maximum_walk_distance`, `out_of_vehicle_time_weight`
- no imported model reads it: `FULL`, `PART`, `UNIVERSITY`, `NONWORK`, `RETIRED`, `DRIVING`, `SCHOOL`, `PRESCHOOL`, `WORK_HIGH_SEGMENT_ID`, `INC_MED_SEGMENT_ID`, `INC_HIGH_SEGMENT_ID`, `walkThresh_tour_mode_choice`, `shortWalk`, `longWalk`, `bikeThresh`, `maxCbdAreaTypeThresh`, `indivTour`, `time_cap`, `OCC_SHARED2`, `OCC_SHARED3`
- only compared with ==, != or in: `WORK_LOW_SEGMENT_ID`, `WORK_MED_SEGMENT_ID`, `WORK_VERYHIGH_SEGMENT_ID`, `INC_LOW_SEGMENT_ID`, `INC_VERYHIGH_SEGMENT_ID`
- tables indexed by a computed value, not a column: `Taxi_waitTime_mean`, `Taxi_waitTime_sd`

## Shared and fixed coefficients

ActivitySim reads one coefficient in many cells and holds some fixed (`constrain`). The import copies
a value into each cell, so each model also gets `<model>.parameters.yaml`: a `parameters:` entry that
ties the cells of each free coefficient, and a `fixed:` list. An estimation reads it.

| model | free coefficients | cells they fill | cells fixed |
|---|---|---|---|
| school_location | 20 | 31 | 26 |
| workplace_location | 30 | 30 | 0 |
| work_from_home | 12 | 12 | 2 |
| transit_pass_subsidy | 6 | 6 | 0 |
| transit_pass_ownership | 13 | 13 | 0 |
| auto_ownership | 49 | 75 | 17 |
| free_parking | 5 | 5 | 0 |
| telecommute_frequency | 48 | 48 | 0 |
| cdap | 0 | 0 | 181 |
| mandatory_tour_frequency | 51 | 144 | 0 |
| mandatory_tour_scheduling_work | 81 | 81 | 4 |
| mandatory_tour_scheduling_school | 55 | 55 | 3 |
| mandatory_tour_scheduling_univ | 38 | 38 | 3 |
| joint_tour_frequency | 95 | 424 | 2 |
| joint_tour_composition | 30 | 30 | 0 |
| joint_tour_participation | 45 | 45 | 13 |
| joint_tour_destination | 56 | 56 | 58 |
| joint_tour_scheduling | 286 | 286 | 19 |
| non_mandatory_tour_frequency | 647 | 647 | 1113 |
| non_mandatory_tour_destination | 62 | 62 | 64 |
| non_mandatory_tour_scheduling_escort | 68 | 68 | 3 |
| non_mandatory_tour_scheduling_shopping | 49 | 49 | 3 |
| non_mandatory_tour_scheduling_othmaint | 48 | 48 | 4 |
| non_mandatory_tour_scheduling_othdiscr | 49 | 49 | 3 |
| non_mandatory_tour_scheduling_eatout | 55 | 55 | 3 |
| non_mandatory_tour_scheduling_social | 48 | 48 | 3 |
| tour_mode_choice | 356 | 2088 | 919 |
| atwork_subtour_frequency | 98 | 98 | 34 |
| atwork_subtour_destination | 14 | 14 | 3 |
| atwork_subtour_scheduling | 40 | 40 | 3 |
| stop_frequency | 417 | 2607 | 6873 |
| trip_destination | 38 | 52 | 82 |
| trip_mode_choice | 362 | 941 | 11 |

A model with 0 free coefficients has its numbers in ActivitySim's spec itself, or ActivitySim holds
them all (`constrain`). To fit some, name them under `parameters:` in estimation.yaml, as
`- rows: {MODEL: NAME}` with a name of `MODEL.csv`. That takes the place of the model's file.

## Notes

- households_sample_size is 100: `choicegraph run --sample 100` draws a sample, or sample: in project.yaml; without it a run has every household
- households.home_zone_id: recode_columns 'land_use.zone_id' is not applied; the ids are read as they are in the file
- persons: combined_synthetic_per_2018.csv has no hh_id, so the project leaves out what the settings rename it to, as ActivitySim does
- persons.TAZ: recode_columns 'land_use.zone_id' is not applied; the ids are read as they are in the file
- zones.zone_id: recode_columns 'zero-based' is not applied; the ids are read as they are in the file
- work_from_home_annotate_persons_preprocessor.csv, female_worker_with_preschool_child: Python reads `2 & other_than(df.household_id, df.ptype == PTYPE_SCHOOL)` before the comparison beside it, and it is False for every row. The import keeps that; parentheses around the comparison would change it
- mandatory_tour_scheduling_annotate_choosers_preprocessor.csv, subsequent_tour_is_work, subsequent_tour_is_school: `df.tour_type.shift(-1)` is the next row of ActivitySim's table, which after a person's last tour is another person's. The import reads the person's next mandatory tour, and nothing after the last: a row that asks for it must test that there is one (`(df.tour_num == 1) & (df.tour_count > 1)`)
- joint_tour_destination: SEGMENTS leaves out escort, which the size terms have: ActivitySim would give a tour of that type no destination, and here it chooses one
- joint_tour_scheduling: reads mode_choice_logsum without LOGSUM_SETTINGS (ActivitySim does not set it): read as 0
- non_mandatory_tour_scheduling: reads mode_choice_logsum without LOGSUM_SETTINGS (ActivitySim does not set it): read as 0
- stop_frequency_annotate_tours_preprocessor.csv, num_hh_shop_tours, num_hh_maint_tours: ActivitySim counts by household_id here, and then looks the count up by the person's id, which is another household's number. The import reads the count of the person's own household
- stop_frequency_social.csv, util_telecommute1, util_telecommute23, util_telecommute4p: it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- stop_frequency_shopping.csv, util_telecommute1, util_telecommute23, util_telecommute4p: it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- stop_frequency_eatout.csv, util_telecommute1, util_telecommute23, util_telecommute4p: it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- stop_frequency_escort.csv, util_telecommute1, util_telecommute23, util_telecommute4p: it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- stop_frequency_othmaint.csv, util_telecommute1, util_telecommute23, util_telecommute4p: it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- stop_frequency_othdiscr.csv, util_telecommute1, util_telecommute23, util_telecommute4p: it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- trip_purpose_probs.csv has no rows for some pairs of primary_purpose and person_type: atwork with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; school with PTYPE_FULL, PTYPE_NONWORK, PTYPE_PART, PTYPE_RETIRED, PTYPE_UNIVERSITY; univ with PTYPE_DRIVING, PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; work with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL. A run that meets such a trip stops, and so does ActivitySim. If yours does, copy the rows of a pair that is near it in trip_purpose_probs.csv, with the pair's own values in primary_purpose and person_type
- network_los.yaml counts the day in 30 minutes: the app takes the first period to begin at 3:00, as ActivitySim does (`clock` of trips in entities.yaml)
- the app draws a trip as long as it takes by car, or on foot or by bike at 3 and 12 miles an hour; one by public transport takes longer than that (`minutes` of trips in entities.yaml)
- network_los taz_skims is the pattern skims*.omx: it matched skims.omx next to the configs
- tour_scheduling_atwork.csv, line 20, 29, 39: a # that is not in quotes ends the row, for ActivitySim too, so the cells after it are not read

## Unavailable (-999) made availability

ActivitySim marks a choice unavailable with -999. Each row below became an `availability:` rule, so the
-999 is no longer a term. A coefficient that is -999 only in the segments listed makes the choice
unavailable there. If a -999 here is a value you calibrate (SANDAG's coef_av_target_share), put the
term back as a coefficient.

| model | file | row | alternative | coefficient or value | segments |
|---|---|---|---|---|---|
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Non-working adult alternative-specific constants | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Retired alternative-specific constants | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Full time worker, works from home | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Part time worker, works from home | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Non-working adult cdap calibration constants | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Retired cdap calibration constants | M | -999 | all |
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
| tour_mode_choice_simulate | tour_mode_choice.csv | Drive_alone_not_available_for_escort_tours | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable_for_persons_less_than_16 | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable_forJoint_tours | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable_if_didn't_drive_to_work | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2_Unavailable | SHARED2 | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2_Unavailable_based_on_party_size | SHARED2 | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED3_Unavailable | SHARED3 | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_not_available_for_long_distances | WALK | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_BIKE_not_available_for_long_distances | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_BIKE_Unavailable_if_didn't_BIKE_to_work | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_AB_Unavailable | WALK_AB | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_BM_Unavailable | WALK_BM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_MR_Unavailable | WALK_MR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_CR_Unavailable | WALK_CR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_AB_Unavailable | PNR_AB | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_AB_Unavailable_for_persons_less_than_16 | PNR_AB | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_BM_Unavailable | PNR_BM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_BM_Unavailable_for_persons_less_than_16 | PNR_BM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_MR_Unavailable | PNR_MR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_MR_Unavailable_for_persons_less_than_16 | PNR_MR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_CR_Unavailable | PNR_CR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_CR_Unavailable_for_persons_less_than_16 | PNR_CR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_AB_Unavailable | KNR_AB | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_AB_Unavailable_for_persons_less_than_16 | KNR_AB | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_BM_Unavailable | KNR_BM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_BM_Unavailable_for_persons_less_than_16 | KNR_BM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_MR_Unavailable | KNR_MR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_MR_Unavailable_for_persons_less_than_16 | KNR_MR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_CR_Unavailable | KNR_CR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_CR_Unavailable_for_persons_less_than_16 | KNR_CR | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | School_Bus_Unavailable_if_NOT_school_tour | SCHOOLBUS | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_schoolbus_ASC_no_auto | SCHOOLBUS | schoolbus_ASC_no_auto | atwork, eatout, escort, othdiscr, othmaint, shopping, social, univ, work |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_schoolbus_ASC_auto_deficient | SCHOOLBUS | schoolbus_ASC_auto_deficient | atwork, eatout, escort, othdiscr, othmaint, shopping, social, univ, work |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_schoolbus_ASC_auto_sufficient | SCHOOLBUS | schoolbus_ASC_auto_sufficient | atwork, eatout, escort, othdiscr, othmaint, shopping, social, univ, work |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_transit_type_ASC | PNR_BM | PNR_BM_ASC | atwork, eatout, escort, othdiscr, othmaint, school, shopping, social, univ |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_transit_type_ASC | PNR_MR | PNR_MR_ASC | atwork, eatout, escort, othdiscr, othmaint, school, shopping, social, univ |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_transit_type_ASC | PNR_CR | PNR_CR_ASC | atwork, eatout, escort, othdiscr, othmaint, school, shopping, social, univ |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_transit_type_ASC | KNR_BM | KNR_BM_ASC | atwork, eatout, escort, othdiscr, othmaint, school, shopping, social, univ |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_transit_type_ASC | KNR_MR | KNR_MR_ASC | atwork, eatout, escort, othdiscr, othmaint, school, shopping, social, univ |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_transit_type_ASC | KNR_CR | KNR_CR_ASC | atwork, eatout, escort, othdiscr, othmaint, school, shopping, social, univ |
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
| trip_destination | trip_destination_sample.csv | Not available if walk tour not within walking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | Not available if walk tour not within walking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | Not available if bike tour not within biking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | Not available if bike tour not within biking distance | zone | -999 | all |
| trip_destination | trip_destination.csv | util_stop_not_accessible_by_this_tour_mode | zone | coef_unavailable | all |
| trip_destination | trip_destination.csv | util_dest_not_accessible_by_this_tour_mode | zone | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable_for_persons_less_than_16 | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable_for_joint_tours | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable_if_didn't_drive_to_work | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2_Unavailable | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2_Unavailable_based_on_party_size | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3_Unavailable | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3_Unavailable_based_joint_tour_mode | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3_Unavailable_if_tour_mode_is_shared_2 | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_BIKE_Unavailable_if_tour_mode_is_not_bike | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_BIKE_Unavailable_if_didn't_bike_to_work | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_AB_Unavailable | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_BM_Unavailable | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_MR_Unavailable | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_CR_Unavailable | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_AB_Unavailable_for_zero_auto_households | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_AB_Unavailable_for_persons_less_than_16 | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_AB_outbound_Unavailable | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_AB_inbound_Unavailable | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_BM_Unavailable_for_zero_auto_households | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_BM_Unavailable_for_persons_less_than_16 | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_BM_outbound_Unavailable | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_BM_inbound_Unavailable | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MR_Unavailable_for_zero_auto_households | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MR_Unavailable_for_persons_less_than_16 | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MR_outbound_Unavailable | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MR_inbound_Unavailable | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_CR_Unavailable_for_zero_auto_households | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_CR_Unavailable_for_persons_less_than_16 | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_CR_outbound_Unavailable | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_CR_inbound_Unavailable | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_AB_Unavailable_for_persons_less_than_16 | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_AB_outbound_Unavailable | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_AB_inbound_Unavailable | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_BM_Unavailable_for_persons_less_than_16 | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_BM_outbound_Unavailable | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_BM_inbound_Unavailable | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_MR_Unavailable_for_persons_less_than_16 | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_MR_outbound_Unavailable | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_MR_inbound_Unavailable | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_CR_Unavailable_for_persons_less_than_16 | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_CR_outbound_Unavailable | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_CR_inbound_Unavailable | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Auto_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | WALK | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_to_Transit_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_AB | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_BM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_MR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_CR | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_Alone_tour_mode_ASC_shared_ride_2 | SHARED2 | sov_ASC_sr2 | atwork, eatout, othdiscr, othmaint, school, shopping, social, univ, work |
| trip_mode_choice | trip_mode_choice.csv | util_Drive_Alone_tour_mode_ASC_shared_ride_3+ | SHARED3 | sov_ASC_sr3p | atwork, eatout, othdiscr, othmaint, school, shopping, social, univ, work |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_not_available_for_long_distances | WALK | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_not_available_for_long_distances | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_Bus_Unavailable_if_primary_purpose_NOT_school | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_Bus_Unavailable_Tour_Mode_SOV | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_Bus_Unavailable_Tour_Mode_Transit | SCHOOLBUS | coef_unavailable | all |
