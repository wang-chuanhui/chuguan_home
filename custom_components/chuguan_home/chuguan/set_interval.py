
import logging
import threading
from collections.abc import Callable

_LOGGER = logging.getLogger(__name__)


class SetInterval:
    def __init__(self, interval: int, callback: Callable[[], None] | None):
        self.interval = interval
        self.callback = callback

        self.timer: threading.Timer | None = None
        self.is_running = False

        self._lock = threading.Lock()
        self._generation = 0
        self._callback_running = False

    def _schedule_locked(self):
        """创建下一次定时任务，需要持有锁。"""
        if not self.is_running or self.timer is not None:
            return

        # 当前回调尚未结束，不允许重复执行
        if self._callback_running:
            return

        self.timer = threading.Timer(
            self.interval,
            self._run,
            args=(self._generation,)
        )
        self.timer.daemon = True
        self.timer.start()

    def _run(self, generation: int):
        """执行回调并重新调度下一次。"""
        with self._lock:
            # 忽略已经失效的定时任务
            if not self.is_running or generation != self._generation:
                return

            self.timer = None
            self._callback_running = True
            callback = self.callback

        try:
            _LOGGER.debug("SetInterval callback %s %s", self.interval, generation)
            if callback is not None:
                callback()
        except Exception:
            _LOGGER.exception("SetInterval callback failed")
        finally:
            with self._lock:
                self._callback_running = False

                # 只有当前有效任务才能重新调度
                if self.is_running:
                    self._schedule_locked()

    def start(self):
        """启动或恢复定时器。"""
        with self._lock:
            if self.is_running:
                return

            self.is_running = True
            self._generation += 1
            self._schedule_locked()

    def pause(self):
        """暂停定时器，可以通过 start() 恢复。"""
        with self._lock:
            self.is_running = False
            self._generation += 1

            if self.timer is not None:
                self.timer.cancel()
                self.timer = None

    def stop(self):
        """永久停止定时器并释放回调引用。"""
        with self._lock:
            self.is_running = False
            self._generation += 1

            if self.timer is not None:
                self.timer.cancel()
                self.timer = None

            self.callback = None

        _LOGGER.debug("Stopped interval %s", self.interval)
