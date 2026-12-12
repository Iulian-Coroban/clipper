"""
ProgressTicker: progres „pe ceas” pentru pașii lungi care nu raportează singuri destul.

Responsabil: Persoana 1 (video).

Transcrierea durează minute, iar WhisperX raportează progresul rar (pe segment)
sau deloc. Un fir daemon apelează on_progress la fiecare `interval` secunde cu

    min(0.95, max(scurs / estimat, real))

unde `real` e ultimul progres raportat de cod (report_real, monoton). Plafonul
de 95% lasă loc pentru partea de la final (scrierea rezultatului): bara nu
ajunge la 100% înainte ca pasul să se fi terminat de fapt.

    with ProgressTicker(on_progress, estimated_s=300) as ticker:
        ...
        ticker.report_real(0.4)

La ieșire (și când blocul aruncă), firul e oprit și așteptat (join), iar
excepția blocului se propagă neschimbată.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from types import TracebackType
from typing import Self

log = logging.getLogger(__name__)

CAP = 0.95


class ProgressTicker:
    def __init__(
        self,
        on_progress: Callable[[float], None] | None,
        estimated_s: float | None,
        interval: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.on_progress = on_progress
        self.estimated_s = estimated_s if estimated_s and estimated_s > 0 else None
        self.interval = interval
        self.clock = clock
        self._real = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._t0 = 0.0

    def current(self) -> float:
        """Fracțiunea raportată acum: max(ceas, real), plafonată la CAP."""
        with self._lock:
            real = self._real
        by_clock = (self.clock() - self._t0) / self.estimated_s if self.estimated_s else 0.0
        return min(CAP, max(by_clock, real))

    def report_real(self, fraction: float) -> None:
        """Progres real (0–1) raportat de cod; doar crește, valorile mai mici sunt ignorate."""
        with self._lock:
            self._real = max(self._real, min(max(float(fraction), 0.0), 1.0))

    def _tick(self) -> None:
        if self.on_progress is None:
            return
        try:
            self.on_progress(self.current())
        except Exception:
            # Un callback stricat (ex. DB indisponibil) nu trebuie să omoare firul.
            log.warning("progress: callback-ul de progres a eșuat", exc_info=True)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self._tick()

    def __enter__(self) -> Self:
        self._t0 = self.clock()
        if self.on_progress is not None:
            self._thread = threading.Thread(target=self._run, name="progress-ticker", daemon=True)
            self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        return False  # excepția din bloc (dacă e) se propagă
