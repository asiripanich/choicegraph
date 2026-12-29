"""One household of a saved run: its people, their day, and every choice behind it.

opened.py    a saved run, open to read one household after another
day.py       the household's tours, trips and stays, in the order each person makes them
minutes.py   where inside its hour each trip is put
options.py   what an option of a model is: a zone, two hours, or a thing with a name
rarity.py    how unusual a choice is among all that its model made
finding.py   the households of the run, sorted by what is worth a look
places.py    where the zones are, and what they are called
shapes.py    their shapes, from the file that `map:` of project.yaml names, as simple as a map can draw them
nodes.py     where the nodes of the roads are, from the file that `map: nodes:` names
quiet.py     a map of the region to lie under them: cut out of Overture Maps once, and kept with the project
choices.py   every choice of the household, and those behind each trip
space.py     what one choice was made from: the model called again on the household's own rows
"""
