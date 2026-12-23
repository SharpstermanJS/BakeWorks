"""Bounded, best-effort removal of explicitly owned job directories."""
import os
import shutil
import stat
import time
from pathlib import Path


def remove_owned_tree(path, parent):
    """Return a cleanup warning instead of raising or following another tree.

    Windows sync clients may mark our folders read-only or briefly hold deletion
    handles. Only clear read-only flags within this exact job-owned directory.
    Persistent locks leave leftovers, never a failed successful bake.
    """
    path, parent = Path(path), Path(parent)
    try:
        root = parent.resolve()
        target = path.resolve()
        if path.parent.resolve() != root or target.parent != root or path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            return f'Cleanup skipped an unexpected directory: {path}'

        def readonly_error(function, failed, info):
            error = info[1]
            failed = Path(failed)
            if not isinstance(error, PermissionError) or not failed.resolve().is_relative_to(target):
                raise error
            mode = failed.stat().st_mode
            if mode & stat.S_IWRITE or function not in (os.unlink, os.remove, os.rmdir):
                raise error
            os.chmod(failed, stat.S_IMODE(mode) | stat.S_IWRITE)
            function(failed)

        for attempt in range(3):
            try:
                if not path.exists():return None
                shutil.rmtree(path, onerror=readonly_error)
                return None
            except FileNotFoundError:
                if not path.exists():return None
                if attempt == 2:raise
            except OSError:
                if attempt == 2:raise
            time.sleep(.025 * (attempt+1))
    except OSError as exc:
        return f'Could not remove job files at {path}: {exc}. Close programs holding this folder and remove it later.'

