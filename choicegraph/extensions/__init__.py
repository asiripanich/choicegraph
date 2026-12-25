"""Extensions that ship with choicegraph.

Each subfolder is a package (package.yaml, entities.yaml, models, python
steps). They need no entry point: ``choicegraph.core.packages.extensions`` finds them in
this folder, and finds an extension from another distribution through the
``choicegraph.packages`` entry point group.
"""
