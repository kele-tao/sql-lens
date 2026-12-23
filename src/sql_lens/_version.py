"""Single source of truth for the package version.

``pyproject.toml`` carries the version for packaging; everything inside the
package (``--version``, the JSON reports) reads it from here. A test asserts the
two never drift apart.
"""

__version__ = "1.1.0"
