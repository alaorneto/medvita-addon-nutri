"""The pure calculation engine of the clinical nutrition app (AGENTS.md of the root, "Motor de cálculo").

Importing the package registers every formula; nothing here touches the database, the clock or the network.
"""

from . import (  # noqa: F401
    anthropometry,
    body_composition,
    dri,
    energy,
    growth,
    intake,
    meals,
    pregnancy,
    registry,
    substitutions,
    supplements,
)
