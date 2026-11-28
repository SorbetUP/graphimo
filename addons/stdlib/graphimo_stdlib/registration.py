"""Entry points for the stdlib MetaBlock addons.

One entry point per dialect, each sharing a single addon manifest so
``addon.list`` reports one ``graphimo.stdlib`` addon exposing three dialects.
"""

from __future__ import annotations

from graphimo.metablocks import AddonManifest, MetaDialectRegistration

from . import __version__
from .http import HttpDialect
from .shell import ShellDialect
from .ssh import SshDialect

MANIFEST = AddonManifest(
    id="graphimo.stdlib",
    version=__version__,
    api_version=1,
    capabilities=("metablock", "events", "actions"),
    dialects=(ShellDialect.dialect_id, SshDialect.dialect_id, HttpDialect.dialect_id),
    description=(
        "Standard-library MetaBlocks: local shell command, remote SSH command "
        "and HTTP request, each materialized as a plain notebook cell."
    ),
)


def _registration(dialect_cls: type) -> MetaDialectRegistration:
    return MetaDialectRegistration(
        dialect_id=dialect_cls.dialect_id,
        addon_version=__version__,
        api_version=1,
        factory=dialect_cls,
        manifest=MANIFEST,
    )


shell_registration = _registration(ShellDialect)
ssh_registration = _registration(SshDialect)
http_registration = _registration(HttpDialect)
