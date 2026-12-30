# ActivitySim import report

5092 of 5092 spec and preprocessor rows converted (0 not); 4 models not imported.

## Models

| ActivitySim model | choicegraph step | rows | not converted | note |
|---|---|---|---|---|
| input_checker | - | 0 | 0 | covered: a run checks the input tables before its first step: that the files, the columns and the ids that link them are there. What input_checks.py asks beyond that, such as a range of values, can be written on the column in entities.yaml or under its checks: |
| initialize_landuse | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_landuse in the package's entities.yaml) |
| initialize_households | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_households and annotate_persons in the package's entities.yaml) |
| university_location_zone_override | - | 0 | 0 | not imported, on purpose: it moves the school of some of a university's students to another of its zones |
| trip_destination_univ_zone_override | - | 0 | 0 | not imported, on purpose: it moves the university trips of some students to another of the university's zones |
| parking_location_choice_at_university | - | 0 | 0 | not imported, on purpose: it picks a parking lot for the tours that drive to a university |
| stop_frequency_university_parking | - | 0 | 0 | not imported, on purpose: it adds a stop at the parking lot to the tours that drive to a university |
| write_data_dictionary | - | 0 | 0 | covered: nothing to run (choicegraph tables describes every table) |
| track_skim_usage | - | 0 | 0 | covered: nothing to run |
| annotate_landuse | - | 4 | 0 | annotate of zones |
| annotate_persons | - | 66 | 0 | annotate of persons |
| annotate_households | - | 35 | 0 | annotate of households |
| annotate_persons_after_hh | - | 21 | 0 | annotate of persons |
| annotate_persons_school | - | 4 | 0 | annotate of persons |
| annotate_persons_workplace | - | 27 | 0 | annotate of persons |
| annotate_households_workplace | - | 1 | 0 | annotate of households |
| annotate_persons_cdap | - | 4 | 0 | annotate of persons |
| annotate_households_cdap | - | 7 | 0 | annotate of households |
| annotate_persons_mtf | - | 8 | 0 | annotate of persons |
| annotate_persons_jtp | - | 1 | 0 | annotate of persons |
| annotate_persons_nmtf | - | 13 | 0 | annotate of persons |
| compute_accessibility | accessibility | 36 | 0 |  |
| school_location | school_location | 34 | 0 | draws its sample by its own spec: school_location_sample.csv has no other term or value |
| workplace_location | workplace_location | 160 | 0 | draws its sample by its own spec: workplace_location_sample.csv has no other term or value |
| work_from_home | work_from_home | 15 | 0 |  |
| transit_pass_subsidy | transit_pass_subsidy | 16 | 0 |  |
| transit_pass_ownership | transit_pass_ownership | 26 | 0 |  |
| auto_ownership_simulate | auto_ownership | 21 | 0 |  |
| free_parking | free_parking | 10 | 0 |  |
| telecommute_frequency | telecommute_frequency | 19 | 0 |  |
| cdap_simulate | cdap | 67 | 0 | 133 interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv |
| mandatory_tour_frequency | mandatory_tour_frequency | 106 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_work | 89 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_school | 59 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_univ | 41 | 0 |  |
| joint_tour_frequency | joint_tour_frequency | 99 | 0 |  |
| joint_tour_composition | joint_tour_composition | 39 | 0 |  |
| joint_tour_participation | joint_tour_participation | 82 | 0 |  |
| joint_tour_destination | joint_tour_destination | 26 | 0 | draws its sample by its own spec: joint_tour_destination_sample.csv has no other term or value |
| joint_tour_scheduling | joint_tour_scheduling | 234 | 0 |  |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency | 1744 | 0 |  |
| non_mandatory_tour_destination | non_mandatory_tour_destination | 48 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_escort | 73 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_shopping | 54 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_othmaint | 54 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_othdiscr | 55 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_eatout | 61 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling_social | 54 | 0 |  |
| tour_mode_choice_simulate | tour_mode_choice | 449 | 0 |  |
| atwork_subtour_frequency | atwork_subtour_frequency | 27 | 0 |  |
| atwork_subtour_destination | atwork_subtour_destination | 16 | 0 | draws its sample by its own spec: atwork_subtour_destination_sample.csv has no other term or value |
| atwork_subtour_scheduling | atwork_subtour_scheduling | 44 | 0 |  |
| atwork_subtour_mode_choice | atwork_subtour_mode_choice | 0 | 0 | uses the spec of tour_mode_choice |
| stop_frequency | stop_frequency | 474 | 0 |  |
| trip_purpose | trip_purpose | 3 | 0 | trip_purpose_probs.csv copied as the table of shares |
| trip_destination | trip_destination | 34 | 0 |  |
| trip_purpose_and_destination | activitysim.trip_purpose_and_destination | 0 | 0 | a step the extension ships: another try for the legs whose stops found no zone; what still fails is dropped |
| trip_scheduling | trip_scheduling | 0 | 0 | trip_scheduling_probs.csv copied as the table of shares |
| trip_mode_choice | trip_mode_choice | 532 | 0 |  |
| write_trip_matrices | activitysim.write_trip_matrices | 0 | 0 | write_trip_matrices: 5 files of trip matrices, 24 matrices for each period |
| write_tables | activitysim.write_tables | 0 | 0 | write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, as parquet files |

## What a run writes

The last steps of `package.yaml`, made from the configs:

- write_trip_matrices: 5 files of trip matrices, 24 matrices for each period
- write_tables: checkpoints is not written: the run folder's steps.csv lists the steps
- write_tables: households has no sample_rate, which ActivitySim writes there
- write_tables: tours has no origin, tdd, destination_logsum, which ActivitySim writes there
- write_tables: trips has no destination_logsum, which ActivitySim writes there
- write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, as parquet files
- summaries: households_count, persons_count, tours_count, trips_count, person_tours, person_trips, trips_by_mode_count, trips_by_purpose_count, trip_purpose_by_time_of_day, tour_mode_to_trip_mode, persons_by_home_zone, persons_by_work_zone (those of the MTC starter whose columns the project has)

## Constants

63 named constants made in `constants.yaml` (a spec reads `c.name`); 11 renamed because model yamls give the name different values; 40 left as plain values.

Renamed (`<name>_<model yaml>`):

- `ivt_com_multiplier` in tour_mode_choice.yaml is `c.ivt_com_multiplier_tour_mode_choice`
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

Written as plain values:

- read by the accessibility step, which does not read constants.yaml yet: `dispersion_parameter_automobile`, `dispersion_parameter_transit`, `dispersion_parameter_walk`, `maximum_walk_distance`, `out_of_vehicle_time_weight`
- no imported model reads it: `FULL`, `PART`, `UNIVERSITY`, `NONWORK`, `RETIRED`, `DRIVING`, `SCHOOL`, `PRESCHOOL`, `WORK_VERYHIGH_SEGMENT_ID`, `maxCbdAreaTypeThresh`, `indivTour`, `upperEA`, `upperAM`, `upperMD`, `upperPM`, `ivt_com_multiplier_trip_mode_choice`, `transit_nopass_fare_discount_percent`, `transit_pass_fare_discount_percent`, `transit_subsidy_fare_discount_percent_worktour`, `time_cap`, `origin_density_index_multiplier`, `ivt_exp_multiplier`, `ivt_hvy_multiplier`, `OCC_SHARED2`, `OCC_SHARED3`
- only compared with ==, != or in: `WORK_LOW_SEGMENT_ID`, `WORK_MED_SEGMENT_ID`, `WORK_HIGH_SEGMENT_ID`
- tables indexed by a computed value, not a column: `Taxi_waitTime_mean`, `Taxi_waitTime_sd`, `TNC_single_waitTime_mean`, `TNC_single_waitTime_sd`, `TNC_shared_waitTime_mean`, `TNC_shared_waitTime_sd`
- a list that no row asks with in: `I_AUTO_MODES`

## Shared and fixed coefficients

ActivitySim reads one coefficient in many cells and holds some fixed (`constrain`). The import copies
a value into each cell, so each model also gets `<model>.parameters.yaml`: a `parameters:` entry that
ties the cells of each free coefficient, and a `fixed:` list. An estimation reads it.

| model | free coefficients | cells they fill | cells fixed |
|---|---|---|---|
| school_location | 17 | 25 | 23 |
| workplace_location | 144 | 144 | 2 |
| work_from_home | 12 | 12 | 3 |
| transit_pass_subsidy | 13 | 13 | 0 |
| transit_pass_ownership | 20 | 20 | 0 |
| auto_ownership | 74 | 79 | 0 |
| free_parking | 5 | 5 | 1 |
| telecommute_frequency | 58 | 58 | 0 |
| cdap | 0 | 0 | 208 |
| mandatory_tour_frequency | 66 | 159 | 0 |
| mandatory_tour_scheduling_work | 81 | 81 | 5 |
| mandatory_tour_scheduling_school | 54 | 54 | 4 |
| mandatory_tour_scheduling_univ | 38 | 38 | 3 |
| joint_tour_frequency | 95 | 424 | 2 |
| joint_tour_composition | 30 | 30 | 3 |
| joint_tour_participation | 45 | 45 | 13 |
| joint_tour_destination | 73 | 73 | 59 |
| joint_tour_scheduling | 217 | 217 | 16 |
| non_mandatory_tour_frequency | 629 | 629 | 1139 |
| non_mandatory_tour_destination | 75 | 75 | 69 |
| non_mandatory_tour_scheduling_escort | 68 | 68 | 3 |
| non_mandatory_tour_scheduling_shopping | 49 | 49 | 3 |
| non_mandatory_tour_scheduling_othmaint | 48 | 48 | 4 |
| non_mandatory_tour_scheduling_othdiscr | 50 | 50 | 3 |
| non_mandatory_tour_scheduling_eatout | 56 | 56 | 3 |
| non_mandatory_tour_scheduling_social | 49 | 49 | 3 |
| tour_mode_choice | 450 | 2156 | 184 |
| atwork_subtour_frequency | 98 | 98 | 34 |
| atwork_subtour_destination | 14 | 14 | 2 |
| atwork_subtour_scheduling | 40 | 40 | 3 |
| stop_frequency | 267 | 2457 | 7173 |
| trip_destination | 70 | 84 | 154 |
| trip_mode_choice | 397 | 876 | 50 |

A model with 0 free coefficients has its numbers in ActivitySim's spec itself, or ActivitySim holds
them all (`constrain`). To fit some, name them under `parameters:` in estimation.yaml, as
`- rows: {MODEL: NAME}` with a name of `MODEL.csv`. That takes the place of the model's file.

## Notes

- households_sample_size is 100: `choicegraph run --sample 100` draws a sample, or sample: in project.yaml; without it a run has every household
- university_location_zone_override is not imported, so the column original_school_zone_id that it writes reads as blank
- work_from_home.csv, util_female_worker_preschool_child: Python reads `2 & other_than(df.household_id, df.ptype == PTYPE_SCHOOL)` before the comparison beside it, and it is False for every row. The import keeps that; parentheses around the comparison would change it
- transit_pass_subsidy.csv, util_na70, util_na80, util_publ: `industry_naics` is a number, and it is compared with a text, which it is never equal to: the term is 0 for everyone, so it is left out
- transit_pass_ownership.csv, util_na20, util_na30, util_na50, util_na70, util_na80, util_publ: `industry_naics` is a number, and it is compared with a text, which it is never equal to: the term is 0 for everyone, so it is left out
- tour_scheduling_school.csv, util_Subsequent_tour_is_work_tour_Duration_lt_8_hours, util_Subsequent_tour_is_work_tour_Duration_gt_8_hours, util_Subsequent_tour_is_school_tour_Departure_after_800_am, util_Subsequent_tour_is_school_tour_Duration_lt_8_hours, util_Subsequent_tour_is_school_tour_Duration_gt_8_hours: `df.tour_type.shift(-1)` is the next row of ActivitySim's table, which here has a row for each start and end of a tour. So it is the tour's own type (but for the last of its rows, where it is the next chooser's), and the import reads it so, not as the type of the person's next tour
- tour_scheduling_university.csv, util_Subsequent_tour_is_work_tour_Departure_after_830_am, util_Subsequent_tour_is_work_tour_Duration_lt_4_hours, util_Subsequent_tour_is_work_tour_Duration_gt_4_hours, util_Subsequent_tour_is_school_tour_Departure_after_830_am, util_Subsequent_tour_is_school_tour_Duration_lt_4_hours, util_Subsequent_tour_is_school_tour_Duration_gt_4_hours: `df.tour_type.shift(-1)` is the next row of ActivitySim's table, which here has a row for each start and end of a tour. So it is the tour's own type (but for the last of its rows, where it is the next chooser's), and the import reads it so, not as the type of the person's next tour
- joint_tour_destination: SEGMENTS leaves out escort, which the size terms have: ActivitySim would give a tour of that type no destination, and here it chooses one
- atwork_subtour_destination: the rows of tour_mode_choice_annotate_choosers_preprocessor.csv that read the zone `origin` read where the subtour starts, the workplace. ActivitySim reads the person's home there while it chooses the subtour's destination, though not in the subtour's mode choice
- stop_frequency_annotate_tours_preprocessor.csv, num_hh_shop_tours, num_hh_maint_tours: ActivitySim counts by household_id here, and then looks the count up by the person's id, which is another household's number. The import reads the count of the person's own household
- trip_purpose_probs.csv has no rows for some pairs of primary_purpose and person_type: atwork with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; school with PTYPE_FULL, PTYPE_NONWORK, PTYPE_PART, PTYPE_RETIRED, PTYPE_UNIVERSITY; univ with PTYPE_DRIVING, PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; work with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL. A run that meets such a trip stops, and so does ActivitySim. If yours does, copy the rows of a pair that is near it in trip_purpose_probs.csv, with the pair's own values in primary_purpose and person_type
- network_los.yaml counts the day in 30 minutes: the app takes the first period to begin at 3:00, as ActivitySim does (`clock` of trips in entities.yaml)
- the app draws a trip as long as it takes by car, or on foot or by bike at 3 and 12 miles an hour; one by public transport takes longer than that (`minutes` of trips in entities.yaml)
- network_los taz_skims is the pattern skims*.omx: it matched skims.omx next to the configs
- two zone system: the zones' TAZ column says each small zone's large zone, as mazs.csv does for ActivitySim; the first run writes both skim stores from the skims files and the maz_to_maz tables (adapters.py)
- tour_scheduling_atwork.csv, line 20, 29, 39: a # that is not in quotes ends the row, for ActivitySim too, so the cells after it are not read

## Unavailable (-999) made availability

ActivitySim marks a choice unavailable with -999. Each row below became an `availability:` rule, so the
-999 is no longer a term. A coefficient that is -999 only in the segments listed makes the choice
unavailable there. If a -999 here is a value you calibrate (SANDAG's coef_av_target_share), put the
term back as a coefficient.

| model | file | row | alternative | coefficient or value | segments |
|---|---|---|---|---|---|
| auto_ownership_simulate | auto_ownership.csv | util_univ_students_GQ | cars2 | coef_unavailable | all |
| auto_ownership_simulate | auto_ownership.csv | util_univ_students_GQ | cars3 | coef_unavailable | all |
| auto_ownership_simulate | auto_ownership.csv | util_univ_students_GQ | cars4 | coef_unavailable | all |
| free_parking | free_parking.csv | util_nopay_parking | pay | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Non-working adult alternative-specific constants | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Retired alternative-specific constants | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Full time worker, works from home | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Part time worker, works from home | M | -999 | all |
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
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_non_family | work1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_non_family | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_non_family | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_family | work1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_family | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_family | work_and_school | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_GQ | work1 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_GQ | work2 | coef_unavailable | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | util_univ_non_worker_GQ | work_and_school | coef_unavailable | all |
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
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable_for_persons_less_than_16 | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable_forJoint_tours | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_DRIVEALONE_Unavailable_if_didn't_drive_to_work | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2_Unavailable | SHARED2 | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED2_Unavailable_based_on_party_size | SHARED2 | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_SHARED3_Unavailable | SHARED3 | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_BIKE_Unavailable_if_didn't_BIKE_to_work | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_LOC_Unavailable | WALK_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_PRM_Unavailable | WALK_PRM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_MIX_Unavailable | WALK_MIX | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_LOC_Unavailable | PNR_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_LOC_Unavailable_for_persons_less_than_16 | PNR_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_PRM_Unavailable | PNR_PRM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_PRM_Unavailable_for_persons_less_than_16 | PNR_PRM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_MIX_Unavailable | PNR_MIX | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_MIX_Unavailable_for_persons_less_than_16 | PNR_MIX | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_LOC_Unavailable | KNR_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_LOC_Unavailable_for_persons_less_than_16 | KNR_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_PRM_Unavailable | KNR_PRM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_PRM_Unavailable_for_persons_less_than_16 | KNR_PRM | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_MIX_Unavailable | KNR_MIX | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_KNR_MIX_Unavailable_for_persons_less_than_16 | KNR_MIX | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_to_Transit_Auto_sufficient | PNR_LOC | pnr_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_to_Transit_Auto_sufficient | PNR_PRM | pnr_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_PNR_to_Transit_Auto_sufficient | PNR_MIX | pnr_transit_ASC_auto_sufficient | atwork |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_WALK_not_available_for_long_distances | WALK | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_BIKE_not_available_for_long_distances | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Drive_alone_not_available_for_escort_tours | DRIVEALONE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | School_Bus_Unavailable_if_NOT_school_tour | SCHOOLBUS | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_umt_unavailable_wlk | WALK_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_umt_unavailable_pnr | PNR_LOC | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | util_umt_unavailable_knr | KNR_LOC | -999 | all |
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
| trip_destination | trip_destination.csv | util_stop_not_accessible_by_this_tour_mode | zone | coef_UNAVAILABLE | all |
| trip_destination | trip_destination.csv | util_dest_not_accessible_by_this_tour_mode | zone | coef_UNAVAILABLE | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable_for_persons_less_than_16 | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_DRIVEALONE_Unavailable_for_joint_tours | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2_Unavailable | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED2_Unavailable_based_on_party_size | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3_Unavailable | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3_Unavailable_based_joint_tour_mode | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SHARED3_Unavailable_if_tour_mode_is_shared_2 | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_BIKE_Unavailable_if_tour_mode_is_not_bike | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_LOC_Unavailable | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_PRM_Unavailable | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_WALK_MIX_Unavailable | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_LOC_Unavailable_for_zero_auto_households | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_LOC_Unavailable_for_persons_less_than_16 | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_LOC_outbound_Unavailable | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_LOC_inbound_Unavailable | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_PRM_Unavailable_for_zero_auto_households | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_PRM_Unavailable_for_persons_less_than_16 | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_PRM_outbound_Unavailable | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_PRM_inbound_Unavailable | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MIX_Unavailable_for_zero_auto_households | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MIX_Unavailable_for_persons_less_than_16 | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MIX_outbound_Unavailable | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_PNR_MIX_inbound_Unavailable | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_LOC_Unavailable_for_persons_less_than_16 | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_LOC_outbound_Unavailable | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_LOC_inbound_Unavailable | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_PRM_Unavailable_for_persons_less_than_16 | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_PRM_outbound_Unavailable | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_PRM_inbound_Unavailable | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_MIX_Unavailable_for_persons_less_than_16 | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_MIX_outbound_Unavailable | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_KNR_MIX_inbound_Unavailable | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_SOV_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr2_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_sr3p_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_to_Transit_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | SHARED2 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | SHARED3 | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | WALK | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_drive_to_Transit_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | TAXI | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | TNC_SINGLE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_bus_tour_mode_availability | TNC_SHARED | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | DRIVEALONE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | WALK_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | PNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_PRM | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | KNR_MIX | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Ride_Hail_tour_mode_availability | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Walk_not_available_for_long_distances | WALK | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_Bike_not_available_for_long_distances | BIKE | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_Bus_Unavailable_if_primary_purpose_NOT_school | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_Bus_Unavailable_Tour_Mode_=_SOV | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_School_Bus_Unavailable_Tour_Mode_=_Transit | SCHOOLBUS | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_umt_unavailable_wlk | WALK_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_umt_unavailable_pnr | PNR_LOC | coef_unavailable | all |
| trip_mode_choice | trip_mode_choice.csv | util_umt_unavailable_knr | KNR_LOC | coef_unavailable | all |
