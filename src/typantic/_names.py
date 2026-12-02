"""The package's name, in each form it is used in.

This module is the one place under ``src`` that spells the name; every other
module takes it from here.
"""

from typing import Final

PACKAGE: Final = "typantic"
"""The name the package is imported by."""

ENV_PREFIX: Final = "TYPANTIC_"
"""The prefix of the environment variables the package reads."""

APPS_GROUP: Final = "typantic.apps"
"""The entry-point group an application registers itself in."""

BRAND_GROUP: Final = "typantic.brand"
"""The entry-point group a package registers the page's brand in."""

SCRIPT: Final = PACKAGE
"""The console script the server is started with."""

STORE: Final = f".{PACKAGE}"
"""The store's default folder, in the home folder."""
