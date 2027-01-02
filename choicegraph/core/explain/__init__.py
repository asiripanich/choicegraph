"""One household of a saved run: its people, their day, and every choice behind it.

run_to_read.py    a saved run, open to read one household after another
day.py       the household's tours, trips and stays, in the order each person makes them
departure_minutes.py   where inside its hour each trip is put
option_names.py   what an option of a model is: a zone, two hours, or a thing with a name
how_unusual.py    how unusual a choice is among all that its model made
find_households.py   the households of the run, sorted by what is worth a look
zone_names.py    where the zones are, and what they are called
zone_shapes.py    their shapes, from the file that `map:` of project.yaml names, as simple as a map can draw them
network_nodes.py     where the nodes of the roads are, from the file that `map: nodes:` names
choices.py   every choice of the household, and those behind each trip
one_choice.py     what one choice was made from: the model called again on the household's own rows
"""
