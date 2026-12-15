
from typing import Callable, Any
import logging

_LOGGER = logging.getLogger(__name__)

class EventEmitter:
    def __init__(self):
        self.events: dict[str, list[Callable[..., Any]]] = {}

    def on(self, event: str, callback: Callable[..., Any]) -> None:
        """注册事件回调"""
        self.events.setdefault(event, []).append(callback)

    def emit(self, event: str, *args: Any, **kwargs: Any) -> None:
        """触发事件"""
        # 使用副本，避免回调执行过程中修改监听列表影响遍历
        for callback in self.events.get(event, []).copy():
            try:
                callback(*args, **kwargs)
            except Exception:
                _LOGGER.exception(
                    "Error occurred while handling event '%s' with callback %s",
                    event,
                    callback
                )

    def off(
        self,
        event: str | None = None,
        callback: Callable[..., Any] | None = None
    ) -> None:
        """移除事件监听

        off()                  移除所有事件
        off(event)             移除指定事件的所有监听
        off(event, callback)   移除指定事件的指定监听
        """
        if event is None:
            self.events.clear()
            return

        if callback is None:
            self.events.pop(event, None)
            return

        callbacks = self.events.get(event)
        if callbacks and callback in callbacks:
            callbacks.remove(callback)

            if not callbacks:
                self.events.pop(event, None)

    def once(self, event: str, callback: Callable[..., Any]) -> None:
        """注册一次性事件"""

        def wrapper(*args: Any, **kwargs: Any) -> None:
            self.off(event, wrapper)
            callback(*args, **kwargs)

        self.on(event, wrapper)
