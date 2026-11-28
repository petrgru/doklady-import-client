"""Contract every ERP connector has to fulfil.

:mod:`doklady_import.core.sync` drives the importer exclusively through
:class:`ErpImporter`, so a new accounting system only needs a subpackage
implementing this protocol (see ``docs/connectors.md``).

The option/result types still live in :mod:`doklady_import.connectors.pohoda`
– they are the shape the Pohoda dataPack import produced first. When a second
connector lands, the generic parts move here and the Pohoda-specific
vocabulary stays in its package.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from doklady_import.connectors.pohoda.datapack import DataPackOptions
from doklady_import.connectors.pohoda.importer import ImportOutcome
from doklady_import.core.api import Batch
from doklady_import.core.config import PohodaSettings


@runtime_checkable
class ErpImporter(Protocol):
    """What the sync engine needs from any ERP connector."""

    @property
    def settings(self) -> PohodaSettings:
        """Connector settings the profile was created with."""
        ...

    def import_batch(
        self,
        batch: Batch,
        options: DataPackOptions | None = None,
    ) -> ImportOutcome:
        """Import one claimed batch; raise a connector error when it did not run."""
        ...
