"""Independent reference checker for docs/rules.md.

``check`` returns the core result object of rules.md §13. It is implemented
from the rules text alone and imports nothing from ``switchyard`` except
``switchyard.model``.
"""

from switchyard.verify.checker import check

__all__ = ["check"]
