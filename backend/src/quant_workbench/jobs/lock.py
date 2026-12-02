import os

from quant_workbench.config import ROOT
from .service import digest


class CoordinatorLock:
    """OS lock released on process exit; prevents two coordinators for one URL."""
    def __init__(self, database_url):
        directory = ROOT / 'var' / 'locks'
        directory.mkdir(parents=True, exist_ok=True)
        self.file = (directory / (digest(database_url) + '.lock')).open('a+b')
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b'0')
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RuntimeError('Another backtest coordinator is already running for this database')

    def close(self):
        self.file.close()
