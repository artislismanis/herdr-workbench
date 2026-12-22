"""A patch on the command line's code, wherever that code lives.

Tests patch names on `workshop.__main__`. When code moves out of it into other modules, a function there looks a name up in its own module, so one patch on `__main__` would no longer reach it. These patch the same object into every module of the command line that holds the name, feature files included, so a test patches what it patched before, wherever the code now is.
"""

from unittest import mock

from workshop import __main__ as cli
from workshop import features, finishing, launch, merging, tick

MODULES = [cli, launch, tick, finishing, merging]


class Everywhere:
    """Like mock.patch.object(cli, name, ...): a context manager, or start and stop. It yields what that would."""

    def __init__(self, name: str, *args, **kwargs) -> None:
        self.name, self.args, self.kwargs, self.patchers = name, args, kwargs, []

    def start(self):
        # Every feature file is imported first: one imported under a patch would keep the mock for good.
        holders = [module for module in [*MODULES, *features.modules()] if self.name in vars(module)] or [cli]
        first = mock.patch.object(holders[0], self.name, *self.args, **self.kwargs)
        made = first.start()
        self.patchers = [first]
        patched = getattr(holders[0], self.name)
        for module in holders[1:]:
            also = mock.patch.object(module, self.name, patched)
            also.start()
            self.patchers.append(also)
        return made

    def stop(self) -> None:
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.patchers = []

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc) -> bool:
        self.stop()
        return False


def cli_patch(name: str, *args, **kwargs) -> Everywhere:
    return Everywhere(name, *args, **kwargs)


class Many:
    """Like mock.patch.multiple(cli, **names): a dict of what each patch made."""

    def __init__(self, **names) -> None:
        self.each = {name: Everywhere(name, new) for name, new in names.items()}

    def __enter__(self):
        return {name: patch.start() for name, patch in self.each.items()}

    def __exit__(self, *exc) -> bool:
        for patch in reversed(list(self.each.values())):
            patch.stop()
        return False


def cli_patch_multiple(**names) -> Many:
    return Many(**names)
