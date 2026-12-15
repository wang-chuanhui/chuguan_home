import paho.mqtt.client as mqtt
import logging
import json
import threading  # 新增：用于实现订阅超时监控
from .event_emitter import EventEmitter
from homeassistant.util.ssl import get_default_context
from .const import MQTT_IS_SSL

_LOGGER = logging.getLogger(__name__)

class Transport(EventEmitter):
    # 新增：配置常量
    SUBSCRIBE_TIMEOUT = 10    # 订阅超时时间（秒）
    MAX_RETRY_DELAY = 30      # 最大重试间隔（秒），防止频繁重试

    def __init__(self, account: str, user_id: str, broker: str, port: int):
        super().__init__()
        self._account = account
        self._user_id = user_id
        self._broker = broker
        self._port = port
        self._client_id = user_id.lower()
        self._client = mqtt.Client(client_id=self._client_id, clean_session=True, transport="websockets", reconnect_on_failure=True)
        self._client.reconnect_delay_set(
            min_delay=1,
            max_delay=30
        )
        self._client.on_connect = self.on_connect
        self._client.on_connect_fail = self.on_connect_fail
        self._client.on_subscribe = self.on_subscribe
        self._client.on_message = self.on_message
        self._client.on_disconnect = self.on_disconnect
        self._client.ws_set_options(path="/mqtt")
        
        if MQTT_IS_SSL:
            ssl_context = get_default_context()
            self._client.tls_set_context(ssl_context)
            
        self._client.username_pw_set(account, account)
        self._connected = False
        self._subscribed = False
        self._topic = f"/app/forward/cg/wx/{self._client_id}/set"
        
        # 新增：订阅重试相关状态变量
        self._subscribe_timer: threading.Timer | None = None
        self._retry_count = 0
        self._retry_timer: threading.Timer | None = None
        
        self.connect()

    def connect(self):
        """连接到MQTT服务器"""
        _LOGGER.info("connecting")
        try:
            self._client.connect_async(self._broker, self._port, keepalive=30)
            self._client.loop_start()
            return True
        except Exception as e:
            _LOGGER.info(f"连接出错: {e}")
            return False

    def on_connect(self, client, userdata, flags, rc):
        """连接回调方法"""
        if rc == 0:
            self._cancel_subscribe_timer()
            self._cancel_retry_timer()
            self._connected = True
            self._subscribed = False
            _LOGGER.info("成功连接到broker")
            # 连接成功后重置重试次数并发起订阅
            self._retry_count = 0
            self.subscribe()
        else:
            self._connected = False
            _LOGGER.info(f"连接失败，错误代码: {rc}")
    def on_connect_fail(self, client, userdata):
        """连接失败回调方法"""
        self._connected = False
        self._subscribed = False
        self._cancel_retry_timer()
        self._cancel_subscribe_timer()
        _LOGGER.info(f"连接失败")


    def subscribe(self):
        """订阅 MQTT 主题（带超时监控）"""
        if not self._connected:
            _LOGGER.warning("未连接到服务器，无法订阅")
            return

        try:
            result, mid = self._client.subscribe(self._topic, qos=0)
            if result == mqtt.MQTT_ERR_SUCCESS:
                _LOGGER.info(f"发送订阅请求，主题: {self._topic}, mid: {mid}")
                # 新增：启动超时定时器
                self._start_subscribe_timer()
            else:
                _LOGGER.error(f"发送订阅请求失败，错误代码: {result}")
                # 发送失败立即触发重试
                self._schedule_retry()
        except Exception as e:
            _LOGGER.error(f"订阅异常: {e}")
            self._schedule_retry()

    def on_subscribe(self, client, userdata, mid, granted_qos):
        """
        订阅结果回调
        """
        # 新增：收到回调，取消超时定时器
        self._cancel_subscribe_timer()

        _LOGGER.info(f"订阅结果 - 消息 ID: {mid}")
        
        # 检查订阅结果
        subscribe_success = bool(granted_qos) and all(
            not getattr(qos, "is_failure", False) and int(qos) < 0x80
            for qos in granted_qos
        )

        if subscribe_success:
            self._subscribed = True
            self._retry_count = 0  # 重置重试次数
            self._cancel_retry_timer()
            self.emit('subscribed')
        else:
            # 订阅被拒绝，触发重试
            _LOGGER.warning("MQTT 主题订阅失败，结果: %s", granted_qos)
            self._subscribed = False
            self._schedule_retry()

    def on_message(self, client, userdata, msg: mqtt.MQTTMessage):
        """消息接收回调方法"""
        try:
            payload = msg.payload.decode("utf-8")
            json_payload = json.loads(payload)

            if not isinstance(json_payload, dict):
                return

            params = json_payload.get("Params")
            if not isinstance(params, dict):
                return

            forward_id = params.get("forward_id")
            if not forward_id:
                return

            self.emit("message", forward_id, params)

        except (UnicodeDecodeError, json.JSONDecodeError):
            _LOGGER.exception("处理 MQTT 消息失败")
        except Exception:
            _LOGGER.exception("MQTT 消息回调发生异常")

    def on_disconnect(self, client, userdata, rc):
        """断开连接回调方法"""
        self._connected = False
        self._subscribed = False
        # 新增：断开连接时取消定时器，避免在断开状态下触发重试
        self._cancel_subscribe_timer()
        self._cancel_retry_timer()
        _LOGGER.info(f"与服务器断开连接，代码: {rc}")

    def stop(self):
        """Stop transport"""
        # 新增：停止时清理定时器
        self._cancel_subscribe_timer()
        self._cancel_retry_timer()
        try:
            self._client.disconnect()
        except Exception:
            _LOGGER.exception("MQTT disconnect failed")
        finally:
            self._client.loop_stop()
            self._client.on_connect = None
            self._client.on_connect_fail = None
            self._client.on_subscribe = None
            self._client.on_message = None
            self._client.on_disconnect = None
            self._connected = False
            self._subscribed = False
            self._retry_count = 0

    # ==================== 新增：重试与定时器辅助方法 ====================

    def _start_subscribe_timer(self):
        """启动订阅超时定时器"""
        self._cancel_subscribe_timer()  # 确保没有重复定时器
        self._subscribe_timer = threading.Timer(
            self.SUBSCRIBE_TIMEOUT, 
            self._on_subscribe_timeout
        )
        self._subscribe_timer.daemon = True  # 设为守护线程，主程序退出时自动结束
        self._subscribe_timer.start()

    def _cancel_subscribe_timer(self):
        """取消订阅超时定时器"""
        if self._subscribe_timer:
            self._subscribe_timer.cancel()
            self._subscribe_timer = None

    def _cancel_retry_timer(self):
        """取消重试定时器"""
        if self._retry_timer:
            self._retry_timer.cancel()
            self._retry_timer = None

    def _on_subscribe_timeout(self):
        """订阅超时回调"""
        self._subscribe_timer = None
        if not self._connected or self._subscribed:
            return
        _LOGGER.warning(f"订阅超时（{self.SUBSCRIBE_TIMEOUT}秒未收到响应），准备重试...")
        self._schedule_retry()

    def _schedule_retry(self):
        """安排重试订阅（带退避策略）"""
        if not self._connected or self._subscribed:
            return
        
        if self._retry_timer:
            self._retry_timer.cancel()
            self._retry_timer = None
            self._retry_count = self._retry_count - 1
            if self._retry_count <= 0:
                self._retry_count = 0
            
        self._retry_count += 1
        # 简单的指数退避：1s, 2s, 4s, 8s... 最大不超过 MAX_RETRY_DELAY
        delay = min(2 ** (self._retry_count - 1), self.MAX_RETRY_DELAY)
        
        _LOGGER.info(f"将在 {delay} 秒后进行第 {self._retry_count} 次订阅重试...")
        
        # 使用 Timer 延迟重试，避免阻塞当前回调线程
        retry_timer = threading.Timer(delay, self._do_retry_subscribe)
        retry_timer.daemon = True
        retry_timer.start()
        self._retry_timer = retry_timer

    def _do_retry_subscribe(self):
        """执行重试订阅"""
        self._retry_timer = None
        if not self._connected or self._subscribed:
            return
        _LOGGER.info(f"开始第 {self._retry_count} 次订阅重试")
        self.subscribe()
