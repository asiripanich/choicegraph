# ActivitySim import report

5320 of 5320 spec and preprocessor rows converted (0 not); 0 models not imported.

## Models

| ActivitySim model | choicegraph step | rows | not converted | note |
|---|---|---|---|---|
| initialize_landuse | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_landuse in the package's entities.yaml) |
| initialize_households | - | 0 | 0 | covered: the input tables (inputs: in project.yaml, annotate_households and annotate_persons in the package's entities.yaml) |
| write_data_dictionary | - | 0 | 0 | covered: nothing to run (choicegraph tables describes every table) |
| track_skim_usage | - | 0 | 0 | covered: nothing to run |
| annotate_landuse | - | 5 | 0 | annotate of zones |
| annotate_persons | - | 64 | 0 | annotate of persons |
| annotate_households | - | 46 | 0 | annotate of households |
| annotate_persons_after_hh | - | 58 | 0 | annotate of persons |
| annotate_persons_school | - | 6 | 0 | annotate of persons |
| annotate_persons_workplace | - | 30 | 0 | annotate of persons |
| annotate_households_workplace | - | 7 | 0 | annotate of households |
| annotate_persons_cdap | - | 2 | 0 | annotate of persons |
| annotate_households_cdap | - | 7 | 0 | annotate of households |
| annotate_persons_mtf | - | 8 | 0 | annotate of persons |
| annotate_persons_jtp | - | 1 | 0 | annotate of persons |
| annotate_persons_nmtf | - | 13 | 0 | annotate of persons |
| compute_accessibility | accessibility | 45 | 0 |  |
| school_location | school_location | 19 | 0 |  |
| workplace_location | workplace_location | 22 | 0 |  |
| auto_ownership_simulate | auto_ownership | 57 | 0 |  |
| free_parking | free_parking | 6 | 0 |  |
| cdap_simulate | cdap | 65 | 0 | 150 interaction rows; cdap.yaml, cdap_indiv.yaml, cdap_extra.yaml and cdap.csv |
| mandatory_tour_frequency | mandatory_tour_frequency | 99 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_work | 96 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_school | 58 | 0 |  |
| mandatory_tour_scheduling | mandatory_tour_scheduling_univ | 41 | 0 |  |
| joint_tour_frequency | joint_tour_frequency | 113 | 0 |  |
| joint_tour_composition | joint_tour_composition | 39 | 0 |  |
| joint_tour_participation | joint_tour_participation | 85 | 0 |  |
| joint_tour_destination | joint_tour_destination | 20 | 0 |  |
| joint_tour_scheduling | joint_tour_scheduling | 306 | 0 |  |
| non_mandatory_tour_frequency | non_mandatory_tour_frequency | 1762 | 0 |  |
| non_mandatory_tour_destination | non_mandatory_tour_destination | 20 | 0 |  |
| non_mandatory_tour_scheduling | non_mandatory_tour_scheduling | 338 | 0 |  |
| tour_mode_choice_simulate | tour_mode_choice | 313 | 0 |  |
| atwork_subtour_frequency | atwork_subtour_frequency | 28 | 0 |  |
| atwork_subtour_destination | atwork_subtour_destination | 33 | 0 |  |
| atwork_subtour_scheduling | atwork_subtour_scheduling | 47 | 0 |  |
| atwork_subtour_mode_choice | atwork_subtour_mode_choice | 0 | 0 | uses the spec of tour_mode_choice |
| stop_frequency | stop_frequency | 612 | 0 |  |
| trip_purpose | trip_purpose | 3 | 0 | trip_purpose_probs.csv copied as the table of shares |
| trip_destination | trip_destination | 316 | 0 |  |
| trip_purpose_and_destination | activitysim.trip_purpose_and_destination | 0 | 0 | a step the extension ships: another try for the legs whose stops found no zone; what still fails is dropped |
| trip_scheduling_choice | trip_scheduling_choice | 171 | 0 |  |
| trip_departure_choice | trip_departure_choice | 81 | 0 |  |
| trip_mode_choice | trip_mode_choice | 278 | 0 |  |
| write_trip_matrices | activitysim.write_trip_matrices | 0 | 0 | write_trip_matrices: 5 files of trip matrices, 14 matrices for each period |
| write_tables | activitysim.write_tables | 0 | 0 | write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, as parquet files |

## What a run writes

The last steps of `package.yaml`, made from the configs:

- write_trip_matrices: 5 files of trip matrices, 14 matrices for each period
- write_tables: checkpoints is not written: the run folder's steps.csv lists the steps
- write_tables: households has no sample_rate, which ActivitySim writes there
- write_tables: tours has no origin, tdd, destination_logsum, which ActivitySim writes there
- write_tables: trips has no destination_logsum, which ActivitySim writes there
- write_tables: final_accessibility, final_land_use, final_households, final_persons, final_tours, final_trips, final_joint_tour_participants, as parquet files
- summaries: households_count, persons_count, tours_count, trips_count, person_tours, person_trips, trips_by_mode_count, trips_by_purpose_count, trip_purpose_by_time_of_day, tour_mode_to_trip_mode, persons_by_home_zone, persons_by_work_zone (those of the MTC starter whose columns the project has)

## Constants

17 named constants made in `constants.yaml` (a spec reads `c.name`); 0 renamed because model yamls give the name different values; 38 left as plain values.

Written as plain values:

- read by the accessibility step, which does not read constants.yaml yet: `dispersion_parameter_automobile`, `dispersion_parameter_transit`, `dispersion_parameter_walk`, `maximum_walk_distance`, `out_of_vehicle_time_weight`
- no imported model reads it: `FULL`, `PART`, `UNIVERSITY`, `NONWORK`, `RETIRED`, `DRIVING`, `SCHOOL`, `PRESCHOOL`, `costShareSr2`, `costShareSr3`, `waitThresh`, `shortWalk`, `longWalk`, `bikeThresh`, `maxCbdAreaTypeThresh`, `indivTour`, `upperEA`, `upperAM`, `upperMD`, `upperPM`, `time_cap`, `I_WALK_MODE`, `I_BIKE_MODE`, `OCC_SHARED2`, `OCC_SHARED3`
- a list that no row asks with in: `I_SOV_MODES`, `I_SR2_MODES`, `I_SR3P_MODES`, `I_SHARED_MODES`, `I_AUTO_MODES`, `I_TRANSIT_MODES`, `I_WALK_TRANSIT_MODES`, `I_DRIVE_TRANSIT_MODES`

## Shared and fixed coefficients

ActivitySim reads one coefficient in many cells and holds some fixed (`constrain`). The import copies
a value into each cell, so each model also gets `<model>.parameters.yaml`: a `parameters:` entry that
ties the cells of each free coefficient, and a `fixed:` list. An estimation reads it.

| model | free coefficients | cells they fill | cells fixed |
|---|---|---|---|
| school_location | 7 | 7 | 44 |
| workplace_location | 99 | 99 | 1 |
| auto_ownership | 0 | 0 | 122 |
| free_parking | 0 | 0 | 6 |
| cdap | 0 | 0 | 195 |
| mandatory_tour_frequency | 0 | 0 | 171 |
| joint_tour_frequency | 0 | 0 | 496 |
| joint_tour_composition | 0 | 0 | 32 |
| joint_tour_participation | 0 | 0 | 55 |
| joint_tour_destination | 69 | 69 | 57 |
| non_mandatory_tour_frequency | 698 | 698 | 1022 |
| non_mandatory_tour_destination | 69 | 69 | 57 |
| non_mandatory_tour_scheduling | 317 | 317 | 19 |
| tour_mode_choice | 0 | 0 | 410 |
| atwork_subtour_frequency | 0 | 0 | 102 |
| atwork_subtour_destination | 5 | 5 | 0 |
| stop_frequency | 0 | 0 | 6870 |
| trip_destination | 39 | 39 | 2837 |
| trip_departure_choice | 0 | 0 | 70 |
| trip_mode_choice | 0 | 0 | 310 |

A model with 0 free coefficients has its numbers in ActivitySim's spec itself, or ActivitySim holds
them all (`constrain`). To fit some, name them under `parameters:` in estimation.yaml, as
`- rows: {MODEL: NAME}` with a name of `MODEL.csv`. That takes the place of the model's file.

joint_tour_destination and non_mandatory_tour_destination read the same files in ActivitySim (non_mandatory_tour_destination.csv, non_mandatory_tour_destination_coeffs.csv), so the
coefficients in them are one set of numbers. Here each model has its own copy, and an estimation of
one leaves the other as it was. To keep a coefficient one number, list the models in estimation.yaml
and name them in one entry of its `parameters:`: `- rows: {joint_tour_destination: NAME, non_mandatory_tour_destination: NAME}`.

## Notes

- households_sample_size is 100: `choicegraph run --sample 100` draws a sample, or sample: in project.yaml; without it a run has every household
- households.home_zone_id: recode_columns 'land_use.zone_id' is not applied; the ids are read as they are in the file
- zones.zone_id: recode_columns 'zero-based' is not applied; the ids are read as they are in the file
- school_location: the spec has no correction for the sample of zones (log(pick_count / prob) with a coefficient of 1), so the import writes `correction: false` under `sample:`
- joint_tour_scheduling: reads mode_choice_logsum without LOGSUM_SETTINGS (ActivitySim does not set it): read as 0
- non_mandatory_tour_scheduling: reads mode_choice_logsum without LOGSUM_SETTINGS (ActivitySim does not set it): read as 0
- tour_mode_choice.csv, # Calibration Constants (work,university,school,at work - they differ by purpose): it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import
- stop_frequency_annotate_tours_preprocessor.csv, num_hh_shop_tours, num_hh_maint_tours: ActivitySim counts by household_id here, and then looks the count up by the person's id, which is another household's number. The import reads the count of the person's own household
- trip_purpose_probs.csv has no rows for some pairs of primary_purpose and person_type: school with PTYPE_FULL, PTYPE_NONWORK, PTYPE_PART, PTYPE_RETIRED, PTYPE_UNIVERSITY; univ with PTYPE_DRIVING, PTYPE_FULL, PTYPE_NONWORK, PTYPE_PART, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL; work with PTYPE_NONWORK, PTYPE_PRESCHOOL, PTYPE_RETIRED, PTYPE_SCHOOL. A run that meets such a trip stops, and so does ActivitySim. If yours does, copy the rows of a pair that is near it in trip_purpose_probs.csv, with the pair's own values in primary_purpose and person_type
- network_los.yaml counts the day in 30 minutes: the app takes the first period to begin at 3:00, as ActivitySim does (`clock` of trips in entities.yaml)
- the app draws a trip as long as it takes by car, or on foot or by bike at 3 and 12 miles an hour; one by public transport takes longer than that (`minutes` of trips in entities.yaml)
- network_los taz_skims is the pattern skims*.omx: it matched skims.omx next to the configs

## Unavailable (-999) made availability

ActivitySim marks a choice unavailable with -999. Each row below became an `availability:` rule, so the
-999 is no longer a term. A coefficient that is -999 only in the segments listed makes the choice
unavailable there. If a -999 here is a value you calibrate (SANDAG's coef_av_target_share), put the
term back as a coefficient.

| model | file | row | alternative | coefficient or value | segments |
|---|---|---|---|---|---|
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Mandatory pattern unavailable for retired person | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Mandatory pattern unavailable for nonworking adult person type | M | -999 | all |
| cdap_simulate | cdap_indiv_and_hhsize1.csv | Mandatory pattern unavailable for preschool child not in school | M | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Full-time worker | school1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Full-time worker | school2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Part-time worker | school1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Part-time worker | school2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Non-working adult | work1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Non-working adult | work2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Non-working adult | work_and_school | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Retired | work1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Retired | work2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Retired | school1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Retired | school2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Retired | work_and_school | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Driving-age child | work1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Driving-age child | work2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Pre-driving age child who is in school | work1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Pre-driving age child who is in school | work2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Pre-driving age child who is in school | work_and_school | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Work tours for those with no usual work location | work1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Work tours for those with no usual work location | work2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: Work tours for those with no usual work location | work_and_school | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: School tours for those with no usual school location | school1 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: School tours for those with no usual school location | school2 | -999 | all |
| mandatory_tour_frequency | mandatory_tour_frequency.csv | Unavailable: School tours for those with no usual school location | work_and_school | -999 | all |
| joint_tour_composition | joint_tour_composition.csv | Not more than 1 travel active adult in HH | adults | -999 | all |
| joint_tour_composition | joint_tour_composition.csv | Not more than 1 travel active child in HH | children | -999 | all |
| joint_tour_composition | joint_tour_composition.csv | No travel-active pair adult-child in HH | mixed | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | Adults cannot participate in children party | participate | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | Children cannot participate in adult party | participate | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | Person stays at home | participate | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | One of the two available adults - must participate in adult party | not_participate | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | The only available adult - must participate in mixed party | not_participate | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | One of the two available children - must participate in children party | not_participate | -999 | all |
| joint_tour_participation | joint_tour_participation.csv | The only available child - must participate in mixed party | not_participate | -999 | all |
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
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVFREE - Unavailable for 0 auto HH | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVFREE - Unavailable for persons with age < 16 | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVFREE - Unavailable for work subtour if didn't drive to work | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVFREE - Joint tour and number of participants == 2 | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVFREE - Joint tour and number of participants > 2 | DRIVEALONEFREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVPAY - Unavailable if toll distance = 0 | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVPAY - Unavailable for 0 auto HH | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVPAY - Unavailable for persons with age < 16 | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVPAY - Unavailable for work subtour if didn't drive to work | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVPAY - Joint tour and number of participants == 2 | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SOVPAY - Joint tour and number of participants > 2 | DRIVEALONEPAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | HOV2FREE - Joint tour and number of participants > 2 | SHARED2FREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | HOV2PAY - Unavailable if toll distance = 0 | SHARED2PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | HOV2PAY - Joint tour and number of participants > 2 | SHARED2PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | HOV3+PAY - Unavailable if toll distance = 0 | SHARED3PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | WALK - Unavailable | WALK | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | BIKE - Unavailable | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | WLKALL - Unavailable | WALK_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | WLKPRM - Unavailable | WALK_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | PNRALL - Unavailable | PNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | PNRPRM - Unavailable | PNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | KNRALL - Unavailable | KNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | KNRPRM - Unavailable | KNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | SCHOOLBUS - Mode unavailable | SCHOOL_BUS | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (work) | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (work) | PNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (work) | PNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (university) | PNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (university) | PNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (school) | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (school) | PNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (school) | PNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (at-work) | SHARED3FREE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (at-work) | SHARED3PAY | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration: 0 Autos (at-work) | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration IndNM: 0 Autos | PNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration IndNM: 0 Autos | PNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration Joint NM: 0 Autos | BIKE | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration Joint NM: 0 Autos | PNR_ALLTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration Joint NM: 0 Autos | PNR_PRMTRN | -999 | all |
| tour_mode_choice_simulate | tour_mode_choice.csv | Calibration Joint NM: Auto insufficient | BIKE | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_work.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_school.csv | No stops if tour mode is school bus | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | Availability of the alternative. If not available it has a -999 value | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_univ.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_social.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_shopping.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_eatout.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_escort.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_othmaint.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 0out_1in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 0out_2in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 0out_3in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 1out_0in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 1out_1in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 1out_2in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 1out_3in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 2out_0in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 2out_1in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 2out_2in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 2out_3in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 3out_0in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 3out_1in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 3out_2in | -999 | all |
| stop_frequency | stop_frequency_othdiscr.csv | No stops if tour mode is driveTransit | 3out_3in | -999 | all |
| trip_destination | trip_destination_sample.csv | not available if walk tour not within walking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | not available if walk tour not within walking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | not available if bike tour not within biking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | not available if bike tour not within biking distance | zone | -999 | all |
| trip_destination | trip_destination_sample.csv | stop not available if tourMode is transit, and stop isn't walkable or accessible by transit | zone | -999 | all |
| trip_destination | trip_destination.csv | All - Can't access stop zone by this tour mode | zone | -999 | all |
| trip_destination | trip_destination.csv | All - Can't access destination zone by this tour mode | zone | -999 | all |
| trip_scheduling_choice | trip_scheduling_choice.csv | Alternative is Invalid if leg time is longer than total time | stage_one | -999 | all |
| trip_scheduling_choice | trip_scheduling_choice.csv | Alternative is invalid if leg time is longer than total tour time | stage_one | -999 | all |
| trip_scheduling_choice | trip_scheduling_choice.csv | Alternative is invalid if leg time>0 yet there is no stop on the leg | stage_one | -999 | all |
| trip_scheduling_choice | trip_scheduling_choice.csv | Alternative is invalid if leg time is longer than total tour time | stage_one | -999 | all |
| trip_scheduling_choice | trip_scheduling_choice.csv | Alternative is invalid if leg time>0 yet there is no stop on the leg | stage_one | -999 | all |
| trip_departure_choice | trip_departure_choice.csv | alternative is invalid if stop time is greater than leg time | outbound | coef_alternative_is_invalid_if_stop_time_is_greater_than_leg_time | all |
| trip_departure_choice | trip_departure_choice.csv | alternative is invalid if stop time is greater than leg time | inbound | coef_alternative_is_invalid_if_stop_time_is_greater_than_leg_time | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Free Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared-2 Pay Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Free Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Shared 3+ Pay Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Bike Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Local Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Walk Premium Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Local Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - PNR Premium Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Local Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - KNR Premium Availability | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | SHARED3FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - School Bus Availability | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | SOVFREE - Unavailable for auto 0 | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | SOVFREE - Unavailable for age < 16 | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | SOVPAY - Unavailable if toll distance = 0 | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | SOVPAY - Unavailable for auto 0 | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | SOVPAY - Unavailable for age < 16 | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV2PAY - Unavailable if toll distance = 0 | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV3+PAY - Unavailable if toll distance = 0 | SHARED3PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | WALK - Unavailable | WALK | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | BIKE mode unavailable | BIKE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | WLKALL - Unavailable | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | WLKPRM - Unavailable | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | PNRALL Outbound - Unavailable | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | PNRALL Inbound - Unavailable | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | PNRPRM Outbound - Unavailable | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | PNRPRM Inbound - Unavailable | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | KNRALL Outbound - Unavailable | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | KNRALL Inbound - Unavailable | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | KNRPRM Outbound - Unavailable | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | KNRPRM Inbound - Unavailable | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV tour category is fully joint | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV tour category is fully joint | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV tour category is fully joint | DRIVEALONEFREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV tour category is fully joint | DRIVEALONEPAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV tour category is fully joint | SHARED2FREE | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | HOV tour category is fully joint | SHARED2PAY | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Free Constants | SCHOOL_BUS | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | WALK_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | WALK_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | PNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | PNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | KNR_ALLTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | KNR_PRMTRN | -999 | all |
| trip_mode_choice | trip_mode_choice.csv | TOURMODE - Drive-Alone Pay Constants | SCHOOL_BUS | -999 | all |
