"""
Modular Paho MQTT communication service for Phase 7.

Maintains an asynchronous, thread-safe background client connection to the local Mosquitto broker,
subscribes to edge telemetry topics under 'traffic/esp32/*', validates and routes incoming
telemetry into SQLite, and provides safe command publishing without blocking Flask HTTP handlers.
"""

from datetime import datetime, timezone
import json
import logging
import threading
import time
from typing import Any, Callable

import paho.mqtt.client as mqtt

from config.config import get_config
from iot.speed_estimator import SpeedEstimator
from iot.command_controller import HardwareCommandController
from backend.services.iot_service import (
    record_sensor_event_from_mqtt,
    record_device_heartbeat,
)

logger = logging.getLogger(__name__)

# Standard topics
TOPIC_ESP32_STATUS = "traffic/esp32/status"
TOPIC_SENSOR_IR1 = "traffic/esp32/sensor/ir1"
TOPIC_SENSOR_IR2 = "traffic/esp32/sensor/ir2"
TOPIC_SENSOR_TRAFFIC_LIGHT = "traffic/esp32/sensor/traffic_light"
TOPIC_TELEMETRY = "traffic/esp32/telemetry"
TOPIC_ACK = "traffic/esp32/ack"

ALL_SUBSCRIBE_TOPICS = [
    (TOPIC_ESP32_STATUS, 1),
    (TOPIC_SENSOR_IR1, 1),
    (TOPIC_SENSOR_IR2, 1),
    (TOPIC_SENSOR_TRAFFIC_LIGHT, 1),
    (TOPIC_TELEMETRY, 0),
    (TOPIC_ACK, 1),
]


class MQTTService:
    """
    Singleton-capable thread-safe local MQTT communication service.
    """

    def __init__(
        self,
        broker_host: str | None = None,
        broker_port: int | None = None,
        client_id: str | None = None,
        username: str | None = None,
        password: str | None = None,
        speed_estimator: SpeedEstimator | None = None,
        command_controller: HardwareCommandController | None = None,
        db_path: str | None = None,
    ):
        cfg = get_config()
        self.broker_host = broker_host or getattr(cfg, "MQTT_BROKER", "127.0.0.1")
        self.broker_port = int(broker_port or getattr(cfg, "MQTT_PORT", 1883))
        self.client_id = client_id or getattr(cfg, "MQTT_CLIENT_ID", "traffic_backend_server")
        self.username = username or getattr(cfg, "MQTT_USERNAME", None)
        self.password = password or getattr(cfg, "MQTT_PASSWORD", None)
        self.db_path = db_path or getattr(cfg, "DATABASE_PATH", None)

        self._lock = threading.Lock()
        self.is_connected = False
        self.connection_state = "disconnected"  # "disconnected", "connecting", "connected", "broker_unavailable"
        self._running = False
        self.client: mqtt.Client | None = None

        # Telemetry and state caches
        self.last_connected_at: str | None = None
        self.last_disconnected_at: str | None = None
        self.last_message_at: str | None = None
        self.last_error: str | None = None
        self.active_traffic_light: str = "UNKNOWN"
        self.active_devices: dict[str, dict[str, Any]] = {}

        # Message deduplication cache: message_id -> timestamp float
        self._seen_messages: dict[str, float] = {}

        # Sub-controllers
        self.speed_estimator = speed_estimator or SpeedEstimator()
        self.command_controller = command_controller or HardwareCommandController(self)
        self.command_controller.set_mqtt_service(self)

        # Automation Controller (Phase 8: Hardware Event Triggers)
        from iot.automation_controller import get_automation_controller
        self.automation_controller = get_automation_controller(
            command_controller=self.command_controller,
            mqtt_service=self,
            db_path=self.db_path,
        )

        # Custom callbacks registration: event_name -> list of callable(payload)
        self._custom_listeners: dict[str, list[Callable[[dict[str, Any]], None]]] = {}

    def _init_client(self) -> mqtt.Client:
        """Create and configure Paho MQTT client using API Version 2."""
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.client_id)
        else:
            client = mqtt.Client(client_id=self.client_id)

        if self.username and self.password:
            client.username_pw_set(self.username, self.password)

        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.on_subscribe = self._on_subscribe
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        return client

    def start(self) -> bool:
        """
        Start the background MQTT client and non-blocking network thread.
        Never blocks the caller and does not crash if broker is offline.
        """
        with self._lock:
            if self._running:
                logger.debug("MQTTService is already started.")
                return True

            self._running = True
            self.connection_state = "connecting"
            self.last_error = None

        try:
            self.client = self._init_client()
            logger.info("Connecting to local MQTT broker at %s:%d (Client ID: %s)...", self.broker_host, self.broker_port, self.client_id)
            self.client.connect_async(self.broker_host, self.broker_port, keepalive=60)
            self.client.loop_start()
            return True
        except Exception as exc:
            with self._lock:
                self.is_connected = False
                self.connection_state = "broker_unavailable"
                self.last_error = str(exc)
            logger.warning("Local MQTT broker unavailable at %s:%d: %s. Flask will continue normal operations.", self.broker_host, self.broker_port, exc)
            return False

    def stop(self) -> None:
        """Gracefully disconnect and stop background worker loop."""
        with self._lock:
            if not self._running:
                return
            self._running = False
            self.is_connected = False
            self.connection_state = "disconnected"

        if self.client:
            try:
                self.client.loop_stop()
                self.client.disconnect()
            except Exception as exc:
                logger.debug("Exception during MQTT client stop: %s", exc)
            self.client = None
        logger.info("MQTTService stopped.")

    # -------------------------------------------------------------------------
    # MQTT Callbacks
    # -------------------------------------------------------------------------

    def _on_connect(self, client: mqtt.Client, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        """Handle successful or rejected broker connection."""
        # In Paho MQTT 2.x, reason_code is a ReasonCode object; 0 represents success
        is_success = False
        if hasattr(reason_code, "is_failure"):
            is_success = not reason_code.is_failure
        else:
            is_success = (reason_code == 0)

        with self._lock:
            if is_success:
                self.is_connected = True
                self.connection_state = "connected"
                self.last_connected_at = datetime.now(timezone.utc).isoformat()
                self.last_error = None
                logger.info("Successfully connected to local MQTT broker at %s:%d", self.broker_host, self.broker_port)
            else:
                self.is_connected = False
                self.connection_state = "broker_unavailable"
                self.last_error = f"Broker rejected connection with code: {reason_code}"
                logger.warning("MQTT connection rejected: %s", self.last_error)

        if is_success:
            try:
                client.subscribe(ALL_SUBSCRIBE_TOPICS)
                logger.info("Subscribed to MQTT topics: %s", [t[0] for t in ALL_SUBSCRIBE_TOPICS])
            except Exception as sub_err:
                logger.error("Failed to subscribe to MQTT topics: %s", sub_err)

    def _on_disconnect(self, client: mqtt.Client, userdata: Any, disconnect_flags: Any, reason_code: Any, properties: Any = None) -> None:
        """Handle broker disconnection."""
        with self._lock:
            self.is_connected = False
            self.connection_state = "disconnected"
            self.last_disconnected_at = datetime.now(timezone.utc).isoformat()
        logger.warning("Disconnected from MQTT broker (reason: %s). Auto-reconnect active.", reason_code)

    def _on_subscribe(self, client: mqtt.Client, userdata: Any, mid: int, reason_codes: Any, properties: Any = None) -> None:
        """Handle topic subscription confirmation."""
        logger.debug("MQTT subscription acknowledged (mid: %d, reason_codes: %s)", mid, reason_codes)

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        """
        Dispatcher for all incoming MQTT payloads.
        Rejects malformed JSON and unknown payloads safely without raising.
        """
        topic = message.topic
        raw_payload = message.payload.decode("utf-8", errors="replace").strip()
        now_ts = datetime.now(timezone.utc).isoformat()

        with self._lock:
            self.last_message_at = now_ts

        # 1. JSON parsing and structure validation
        try:
            payload = json.loads(raw_payload)
            if not isinstance(payload, dict):
                logger.warning("Rejected non-dict MQTT message on '%s': %s", topic, raw_payload[:100])
                return
        except Exception as json_err:
            logger.warning("Malformed JSON on topic '%s' from %s: %s", topic, raw_payload[:80], json_err)
            return

        # 2. Message Deduplication (reject repeated message_ids within 10s)
        msg_id = payload.get("message_id")
        if msg_id:
            now_mono = time.monotonic()
            if msg_id in self._seen_messages and (now_mono - self._seen_messages[msg_id]) < 10.0:
                logger.debug("Ignored duplicate MQTT message ID '%s' on '%s'", msg_id, topic)
                return
            self._seen_messages[msg_id] = now_mono
            # Purge older seen messages
            if len(self._seen_messages) > 1000:
                self._seen_messages = {k: v for k, v in self._seen_messages.items() if now_mono - v < 15.0}

        device_id = str(payload.get("device_id") or "ESP32_UNKNOWN").strip()

        # 3. Topic Dispatching
        try:
            if topic == TOPIC_ESP32_STATUS:
                self._handle_status(device_id, payload)
            elif topic == TOPIC_SENSOR_IR1:
                self._handle_ir_sensor("ir1", device_id, payload)
            elif topic == TOPIC_SENSOR_IR2:
                self._handle_ir_sensor("ir2", device_id, payload)
            elif topic == TOPIC_SENSOR_TRAFFIC_LIGHT:
                self._handle_traffic_light(device_id, payload)
            elif topic == TOPIC_TELEMETRY:
                self._handle_telemetry(device_id, payload)
            elif topic == TOPIC_ACK:
                self._handle_ack(payload)
            else:
                logger.debug("Received message on unhandled topic '%s'", topic)

            # Trigger registered custom event listeners
            listeners = self._custom_listeners.get(topic, [])
            for listener in listeners:
                try:
                    listener(payload)
                except Exception as cb_err:
                    logger.debug("Listener callback error on topic %s: %s", topic, cb_err)

        except Exception as dispatch_err:
            logger.error("Error processing MQTT message on topic '%s': %s", topic, dispatch_err, exc_info=True)

    # -------------------------------------------------------------------------
    # Topic Handlers
    # -------------------------------------------------------------------------

    def _handle_status(self, device_id: str, payload: dict[str, Any]) -> None:
        """Handle device online / offline status updates."""
        raw_val = str(payload.get("value") or payload.get("status") or "ONLINE").strip().upper()
        clean_status = "online" if "ON" in raw_val else "offline"
        with self._lock:
            self.active_devices[device_id] = {
                "device_id": device_id,
                "status": clean_status,
                "last_seen": datetime.now(timezone.utc).isoformat(),
                "ip_address": payload.get("ip_address"),
                "firmware": payload.get("firmware"),
            }
        try:
            record_device_heartbeat(
                device_id=device_id,
                status=clean_status,
                ip_address=payload.get("ip_address"),
                firmware=payload.get("firmware"),
                metadata=payload,
                db_path=self.db_path,
            )
        except Exception as db_err:
            logger.debug("Could not record device status to DB: %s", db_err)

    def _handle_ir_sensor(self, sensor: str, device_id: str, payload: dict[str, Any]) -> None:
        """Handle IR1 / IR2 transit events and trigger vehicle speed calculation."""
        raw_val = str(payload.get("value") or payload.get("event") or "ACTIVE").strip().upper()
        val = "ACTIVE" if raw_val in ("ACTIVE", "1", "HIGH", "TRIGGERED") else "CLEARED"

        raw_ts_ms = payload.get("timestamp_ms")
        ts_ms = None
        if raw_ts_ms is not None:
            try:
                ts_ms = int(raw_ts_ms)
            except (ValueError, TypeError):
                ts_ms = None

        # 1. Update SpeedEstimator
        res = self.speed_estimator.process_ir_event(
            sensor=sensor,
            value=val,
            device_id=device_id,
            timestamp=payload.get("timestamp"),
            timestamp_ms=ts_ms,
        )

        cfg = get_config()
        is_sim = payload.get("is_simulated", False) or (
            device_id == getattr(cfg, "SIMULATOR_DEVICE_ID", "SIMULATOR_ESP32_01")
        )
        source_str = "simulation" if is_sim else "mqtt_esp32"

        # 2. Record IR sensor event into SQLite sensor_events
        try:
            record_sensor_event_from_mqtt(
                payload={
                    **payload,
                    "sensor": sensor,
                    "value": val,
                    "device_id": device_id,
                    "source": source_str,
                },
                sensor_type="ir_vehicle",
                db_path=self.db_path,
            )
        except Exception as db_err:
            logger.debug("Could not record IR sensor event: %s", db_err)

        # 3. If speed was calculated on exit beam, record speed_sensor event
        if res.get("status") == "calculated" and res.get("speed_kmph") is not None:
            speed_val = f"{res['speed_kmph']:.1f} km/h"
            speed_payload = {
                "device_id": device_id,
                "event": "speed_estimate",
                "value": speed_val,
                "speed_kmph": res["speed_kmph"],
                "speed_mps": res["speed_mps"],
                "elapsed_seconds": res["time_diff_sec"],
                "distance_meters": res["distance_meters"],
                "is_simulated": is_sim,
                "source": source_str,
                "timestamp_ms": ts_ms,
                "timestamp": payload.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            }
            try:
                record_sensor_event_from_mqtt(
                    payload=speed_payload,
                    sensor_type="speed_sensor",
                    db_path=self.db_path,
                )
            except Exception as db_err:
                logger.debug("Could not record speed sensor event: %s", db_err)

    def _handle_traffic_light(self, device_id: str, payload: dict[str, Any]) -> None:
        """Handle traffic light state transitions from ESP32."""
        raw_state = str(payload.get("value") or payload.get("state") or "").strip().upper()
        if raw_state not in ("RED", "GREEN", "YELLOW"):
            logger.warning("Rejected invalid traffic light state '%s' from %s", raw_state, device_id)
            return

        with self._lock:
            self.active_traffic_light = raw_state

        try:
            record_sensor_event_from_mqtt(
                payload={**payload, "value": raw_state, "device_id": device_id},
                sensor_type="traffic_light",
                db_path=self.db_path,
            )
            logger.info("Traffic light updated via MQTT: %s (Device: %s)", raw_state, device_id)
            if hasattr(self, "automation_controller") and self.automation_controller:
                self.automation_controller.on_signal_state_change(raw_state, db_path=self.db_path)
        except Exception as db_err:
            logger.debug("Could not record traffic light sensor event: %s", db_err)

    def _handle_telemetry(self, device_id: str, payload: dict[str, Any]) -> None:
        """Handle periodic hardware health and Wi-Fi telemetry."""
        uptime = payload.get("uptime") if payload.get("uptime") is not None else payload.get("uptime_sec")
        free_heap = payload.get("free_heap") if payload.get("free_heap") is not None else payload.get("free_heap_bytes")
        rssi = payload.get("rssi")
        vehicle_count = payload.get("vehicle_count")

        normalized_tel = {
            **payload,
            "uptime": uptime,
            "uptime_sec": uptime,
            "free_heap": free_heap,
            "free_heap_bytes": free_heap,
            "rssi": rssi,
            "vehicle_count": vehicle_count,
        }

        with self._lock:
            dev = self.active_devices.setdefault(device_id, {"device_id": device_id, "status": "online"})
            dev["last_seen"] = datetime.now(timezone.utc).isoformat()
            dev["telemetry"] = normalized_tel

        # Synchronize traffic light state if broadcast in telemetry
        signal_val = str(payload.get("signal") or payload.get("traffic_light") or "").strip().upper()
        if signal_val in ("RED", "GREEN", "YELLOW"):
            state_changed = False
            with self._lock:
                if self.active_traffic_light != signal_val:
                    self.active_traffic_light = signal_val
                    state_changed = True

            if state_changed:
                try:
                    record_sensor_event_from_mqtt(
                        payload={**payload, "value": signal_val, "device_id": device_id, "source": "telemetry"},
                        sensor_type="traffic_light",
                        db_path=self.db_path,
                    )
                    logger.info("Traffic light synchronized from telemetry: %s (Device: %s)", signal_val, device_id)
                    if hasattr(self, "automation_controller") and self.automation_controller:
                        self.automation_controller.on_signal_state_change(signal_val, db_path=self.db_path)
                except Exception as db_err:
                    logger.debug("Could not record telemetry signal state change: %s", db_err)

        try:
            record_device_heartbeat(
                device_id=device_id,
                status="online",
                ip_address=payload.get("ip_address"),
                firmware=payload.get("firmware"),
                metadata=normalized_tel,
                db_path=self.db_path,
            )
        except Exception as db_err:
            logger.debug("Could not record telemetry to DB: %s", db_err)

    def _handle_ack(self, payload: dict[str, Any]) -> None:
        """Forward acknowledgement to CommandController."""
        try:
            self.command_controller.handle_acknowledgement(payload, db_path=self.db_path)
            logger.info("Hardware command acknowledged by ESP32: %s", payload.get("command_id"))
        except Exception as ack_err:
            logger.debug("Error handling command acknowledgement: %s", ack_err)

    # -------------------------------------------------------------------------
    # Publishing & Status
    # -------------------------------------------------------------------------

    def publish(self, topic: str, payload: dict[str, Any] | str, qos: int = 1, retain: bool = False) -> bool:
        """
        Publish a message to an MQTT topic.

        :param topic: Target MQTT topic string
        :param payload: Dict or JSON string
        :param qos: Quality of Service (0, 1, or 2)
        :param retain: MQTT retain flag
        :return: True if message was successfully queued to client, False otherwise
        """
        if not self.is_connected or not self.client:
            logger.warning("Cannot publish to '%s': client not connected", topic)
            return False

        payload_str = json.dumps(payload) if isinstance(payload, (dict, list)) else str(payload)

        try:
            info = self.client.publish(topic, payload_str, qos=qos, retain=retain)
            # In Paho MQTT 2.x, publish returns an MQTTMessageInfo object
            return info.rc == mqtt.MQTT_ERR_SUCCESS
        except Exception as pub_err:
            logger.error("Failed to publish MQTT message to '%s': %s", topic, pub_err)
            return False

    def add_topic_listener(self, topic: str, callback: Callable[[dict[str, Any]], None]) -> None:
        """Register a callback for a specific incoming topic."""
        with self._lock:
            self._custom_listeners.setdefault(topic, []).append(callback)

    def get_status(self) -> dict[str, Any]:
        """Return comprehensive thread-safe status of the MQTT service."""
        with self._lock:
            return {
                "is_connected": self.is_connected,
                "connection_state": self.connection_state,
                "broker_host": self.broker_host,
                "broker_port": self.broker_port,
                "client_id": self.client_id,
                "last_connected_at": self.last_connected_at,
                "last_disconnected_at": self.last_disconnected_at,
                "last_message_at": self.last_message_at,
                "last_error": self.last_error,
                "active_traffic_light": self.active_traffic_light,
                "active_devices": list(self.active_devices.values()),
                "speed_stats": self.speed_estimator.get_stats(),
                "automation": self.automation_controller.get_status() if hasattr(self, "automation_controller") and self.automation_controller else {"enabled": False},
                "subscribed_topics": [t[0] for t in ALL_SUBSCRIBE_TOPICS],
            }


# Module singleton instance
_mqtt_service_instance: MQTTService | None = None
_instance_lock = threading.Lock()


def get_mqtt_service() -> MQTTService:
    """Retrieve or lazily initialize global MQTTService singleton."""
    global _mqtt_service_instance
    with _instance_lock:
        if _mqtt_service_instance is None:
            _mqtt_service_instance = MQTTService()
        return _mqtt_service_instance
