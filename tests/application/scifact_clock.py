"""Drive monitor ticks and wall time independently without Windows resources."""

from unittest.mock import Mock

from experiments.scifact_vector.guard import FLOOR, START, Guard


class Machine:
    def __init__(self):
        self.now = 0
        self.ram = START
        self.free = FLOOR
        self.live = False
        self.tick = True
        self.guard = Guard(
            memory=lambda: (self.ram, 110.1, 60.3),
            disk=lambda: self.free,
            clock=lambda: self.now,
            pause=self.step,
        )
        self.guard.worker = Mock(
            ident=1, start=self.start, join=self.join, is_alive=lambda: self.live
        )

    def start(self):
        self.live = True
        self.guard.sample(monitor=True)
        self.guard.ready.set()

    def join(self, timeout):
        self.live = False
        self.guard.exited = True

    def step(self, seconds):
        self.now += seconds
        if self.live and self.tick:
            self.guard.sample(monitor=True)
