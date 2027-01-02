"""Import an ActivitySim configs folder into a choicegraph project (`choicegraph import activitysim`).

translate_expressions.py turns one pandas expression into choicegraph's, spec.py one spec sheet and its
coefficients into a choicegraph spec, and model.py one model (its yaml, preprocessor, spec and
sample) into its files; project.py reads a whole configs folder (settings.yaml, each model's
yaml, the input tables) and writes a project folder and its report of what could not be
converted.
"""
