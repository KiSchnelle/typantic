"""The package's own way into an app, for its tests; an author never needs it.

An app offers ``add`` and ``main`` alone. Each function here takes an app as an
author makes it and reaches what the package keeps inside it: the commands, a
run from what was given, the settings built without running, every command
built at once, the version, the machine entry, and a command line run in this
process. A command's words are a sequence, or one text split at its spaces.
"""

from typantic import console
from typantic import entry as machine
from typantic.app import registry


def commands(app):
    """The commands in the order they were added, hidden ones included."""
    return registry(app).commands


def command(app, words):
    """The command its words select."""
    return registry(app).command(_split(words))


def run(app, words, given):
    """Run a command from what was given, inside the app's ``around``."""
    return registry(app).run(_split(words), given)


def check_given(app, words, given):
    """Build the settings from what was given, without running."""
    return command(app, words).check_given(given)


def check(app):
    """Build every command, raising one error that holds every problem."""
    registry(app).check()


def version(app):
    """The app's version, or None."""
    return registry(app).version


def entry(app, value, argv, stdin, stdout, *, file=None):
    """Answer the machine entry, into ``file`` or else ``stdout``; return the status."""
    return machine.answer(registry(app), value, argv, stdin, stdout, file)


def invoke(app, argv, **given):
    """Run a command line in this process: ``env``, ``stdin``, ``terminal``..."""
    return console.invoke(registry(app), argv, **given)


def _split(words):
    return words.split() if isinstance(words, str) else words
