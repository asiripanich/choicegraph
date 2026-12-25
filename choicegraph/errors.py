"""What choicegraph raises for a mistake it can name: a file, a setting, a table, a run."""


class ChoicegraphError(ValueError):
    """The base of the errors choicegraph raises on purpose: `except choicegraph.ChoicegraphError` catches them all."""


class SpecError(ChoicegraphError):
    """A project, a spec or a call that breaks the rules, or asks for something that is not there."""


class DataError(ChoicegraphError):
    """Tables, skims or a saved run that do not hold what is asked of them."""


class TeamError(ChoicegraphError):
    """A phase or block of a run in blocks stopped for a reason other than an error the run would give in one piece."""
