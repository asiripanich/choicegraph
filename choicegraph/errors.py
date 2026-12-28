"""What choicegraph raises for a mistake it can name: a file, a setting, a table, a run."""


class ChoicegraphError(ValueError):
    """The base of the errors choicegraph raises on purpose: `except choicegraph.ChoicegraphError` catches them all."""


class SpecError(ChoicegraphError):
    """A project, a spec or a call that breaks the rules, or asks for something that is not there."""


class DataError(ChoicegraphError):
    """Tables, skims or a saved run that do not hold what is asked of them."""


class BlocksError(DataError):
    """Rows that a run in blocks cannot divide, or that two of its processes made alike; one piece can run them."""


class TeamError(ChoicegraphError):
    """A phase or block of a run in blocks stopped for a reason other than an error the run would give in one piece."""


def not_imported(rows: list[str] | str) -> str:
    """What a file with not_imported: says: the rows that `choicegraph import activitysim` left to write by hand."""
    shown = "; ".join(rows[:3]) + ("; ..." if len(rows) > 3 else "") if isinstance(rows, list) else rows
    return f"the ActivitySim import could not convert {shown} (import_report.md lists every row)"
