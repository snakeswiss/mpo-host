# SPDX-License-Identifier: GPL-2.0-or-later
"""A log file that never stops its owner: a failed write (full disk, read-only or removed folder, no rights) is counted
and told once, the next line tries again; no OSError leaves write(). With max_bytes the file is turned over (log ->
log.1 -> log.2 ..., `keep` old ones).

Every line is one os.write in append mode: Python's buffered files keep the lines a full disk refused and raise again at
the next write or at close."""
import os
import time

RETRY_S = 5.0                 # a file that cannot be opened is tried again after this long


class LineLog:
    def __init__(self, path, max_bytes=0, keep=2, tell=None, clock=time.monotonic):
        self.path = path
        self.max_bytes = int(max_bytes or 0)
        self.keep = max(0, int(keep))
        self.tell = tell                  # tell(text): once when writing fails, once when it works again
        self.clock = clock
        self.fd = None
        self.size = 0
        self.lost = 0                     # lines not written since the last good one
        self.lost_all = 0
        self.error = None                 # the running fault's text, None when all is well
        self.next_try = 0.0
        self.cut = False                  # the last line went out in part: start the next one on a new line

    def _open(self):
        os.makedirs(os.path.dirname(self.path) or '.', exist_ok=True)
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_CLOEXEC', 0), 0o644)
        self.size = os.fstat(self.fd).st_size

    def _turn(self):
        self.close()
        for i in range(self.keep, 0, -1):
            src = self.path if i == 1 else '%s.%d' % (self.path, i - 1)
            if os.path.exists(src):
                os.replace(src, '%s.%d' % (self.path, i))
        if self.keep == 0:
            os.remove(self.path)
        self._open()

    def write(self, line):
        """One line (its newline is added). True when it is in the file."""
        data = line.rstrip('\n').encode('utf-8', 'replace') + b'\n'
        try:
            if self.fd is None:
                if self.error is not None and self.clock() < self.next_try:
                    return self._missed(None)
                self._open()
            if self.max_bytes and self.size and self.size + len(data) > self.max_bytes:
                self._turn()
            if self.cut:
                data = b'\n' + data
            n = os.write(self.fd, data)
            self.size += n
            self.cut = n < len(data)
            if self.cut:
                return self._missed(OSError('only %d of %d bytes written' % (n, len(data))))
        except (OSError, ValueError) as e:
            if self.fd is None:
                self.next_try = self.clock() + RETRY_S
            return self._missed(e)
        if self.error is not None:
            lost, self.error, self.lost = self.lost, None, 0
            self._say('%s is written again (%d lines lost)' % (os.path.basename(self.path), lost))
        return True

    def _missed(self, e):
        self.lost += 1
        self.lost_all += 1
        if self.error is None:
            self.error = str(e)
            self._say('%s cannot be written: %s (the game goes on; told once)' % (os.path.basename(self.path), e))
        return False

    def _say(self, text):
        if self.tell:
            try:
                self.tell(text)
            except Exception:  # noqa: BLE001 (nothing here may stop the owner)
                pass

    def close(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            try:
                os.close(fd)
            except OSError:
                pass
