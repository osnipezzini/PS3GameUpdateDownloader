"""Restart / shut down the console through the ``ConsolePower`` port."""

from __future__ import annotations

from ps3gud.ports.protocols import ConsolePower

RESTART_MODES = ("restart", "soft", "quick", "hard")


class ConsolePowerControl:
    def __init__(self, power: ConsolePower) -> None:
        self._power = power

    def restart(self, mode: str = "soft") -> None:
        if mode not in RESTART_MODES:
            raise ValueError(f"unknown restart mode: {mode}")
        self._power.restart(mode)

    def hard_reboot(self) -> None:
        self._power.restart("hard")

    def shutdown(self) -> None:
        self._power.shutdown()
