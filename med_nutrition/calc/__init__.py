"""The pure calculation engine of the clinical nutrition app (AGENTS.md of the root, "Motor de cálculo").

Importing the package registers every formula; nothing here touches the database, the clock or the network.
"""

from . import anthropometry, body_composition, dri, energy, growth, intake, pregnancy, registry  # noqa: F401
