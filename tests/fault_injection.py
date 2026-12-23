"""Stops an operation at its Nth change to the filesystem, whichever code makes it (Python's audit events: files opened for writing,
renames, removals, new folders). Tests loop over N until the operation ends on its own, so a new step is covered without naming it."""
import errno, os, sys
from pathlib import Path

CHANGES = ("os.rename", "os.remove", "os.rmdir", "os.mkdir", "os.link", "os.symlink")
_active = None
MOST_STEPS = 400  # a loop over the steps ends here at the latest: an operation that never succeeds fails its test instead of hanging


class Killed(BaseException):
    """The process is gone: raised at the step and at every later one, so cleanup code changes nothing either."""


class Fault:
    """with Fault(FOLDER, n, kind): the nth change below FOLDER and those after it fail. kind "kill": nothing more is changed. "full":
    the disk is full, no file or folder can be made but renames and removals work. fired: whether the operation got that far."""

    def __init__(self, folder: Path, at: int, kind="kill"):
        self.folders = {str(folder), str(Path(folder).resolve())}
        self.at, self.kind, self.count, self.fired = at, kind, 0, False

    def __enter__(self):
        global _active
        _active = self
        return self

    def __exit__(self, kind, value, _tb):
        global _active
        _active = None
        return kind is not None and issubclass(kind, Killed)

    def see(self, event, args):
        path = args[0]
        if event == "open":
            if not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT): return
        if not isinstance(path, (str, bytes, os.PathLike)): return
        path = os.fsdecode(path)
        # a relative name comes from shutil.rmtree, which works from an open folder
        if os.path.isabs(path) and not path.startswith(tuple(self.folders)): return
        if self.kind == "full" and event not in ("open", "os.mkdir"): return
        self.count += 1
        if self.count < self.at: return
        self.fired = True
        if self.kind == "full": raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)
        raise Killed(f"{event} {path}")


def _hook(event, args):
    if _active is not None and (event == "open" or event in CHANGES): _active.see(event, args)


sys.addaudithook(_hook)
