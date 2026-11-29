"""
Hardware command controller service for Phase 7.

Constructs, validates, and dispatches actuation commands from the laptop to edge ESP32 devices
over local MQTT topics (traffic light, LED indicators, LCD messages, and servo barrier).
Logs all dispatches and tracks acknowledgements.
"""

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any
import uuid

from config.config import get_config
from backend.services.iot_service import (
    record_hardware_command,
    acknowledge_hardware_command,
)
from backend.services.exceptions import ValidationError

logger = logging.getLogger(__name__)


class HardwareCommandController:
    """
    Controller for dispatching actuation commands to ESP32 hardware via MQTT.
    """

    SUPPORTED_LIGHT_STATES = {"RED", "GREEN", "YELLOW"}
    SUPPORTED_LED_COLORS = {"RED", "YELLOW", "GREEN"}
    SUPPORTED_LED_STATES = {"ON", "OFF"}
    SUPPORTED_BARRIER_ACTIONS = {"OPEN", "CLOSE"}

    def __init__(self, mqtt_service: Any = None, default_device_id: str | None = None):
        cfg = get_config()
        self._mqtt_service = mqtt_service
        self.default_device_id = (
            default_device_id
            or getattr(cfg, "PHYSICAL_DEVICE_ID", None)
            or getattr(cfg, "SIMULATOR_DEVICE_ID", "ESP32_TRAFFIC_01")
        )

    def set_mqtt_service(self, mqtt_service: Any) -> None:
        """Bind or update active MQTTService instance."""
        self._mqtt_service = mqtt_service

    def _publish_and_record(
        self,
        topic: str,
        command_type: str,
        payload: dict[str, Any],
        target_device: str,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """Helper to record command to SQLite and publish via MQTT."""
        command_id = payload["command_id"]
        is_connected = False
        if self._mqtt_service and hasattr(self._mqtt_service, "is_connected"):
            is_connected = bool(self._mqtt_service.is_connected)

        if not is_connected:
            logger.warning("Cannot dispatch %s command: MQTT broker not connected", command_type)
            record = record_hardware_command(
                command_id=command_id,
                target_device=target_device,
                command_type=command_type,
                payload=payload,
                status="failed",
                db_path=db_path,
            )
            return {
                "success": False,
                "error": "MQTT broker is not connected or client is offline",
                "command_id": command_id,
                "target_device": target_device,
                "topic": topic,
                "status": "failed",
                "record": record,
            }

        # Publish via MQTT client
        try:
            pub_ok = self._mqtt_service.publish(topic, payload, qos=1)
            status = "sent" if pub_ok else "failed"
            record = record_hardware_command(
                command_id=command_id,
                target_device=target_device,
                command_type=command_type,
                payload=payload,
                status=status,
                db_path=db_path,
            )
            logger.info("Published %s command #%s to topic '%s' (status: %s)", command_type, command_id, topic, status)
            return {
                "success": pub_ok,
                "command_id": command_id,
                "target_device": target_device,
                "topic": topic,
                "status": status,
                "payload": payload,
                "record": record,
            }
        except Exception as exc:
            logger.error("Failed to publish %s command #%s: %s", command_type, command_id, exc)
            record = record_hardware_command(
                command_id=command_id,
                target_device=target_device,
                command_type=command_type,
                payload=payload,
                status="failed",
                db_path=db_path,
            )
            return {
                "success": False,
                "error": str(exc),
                "command_id": command_id,
                "target_device": target_device,
                "topic": topic,
                "status": "failed",
                "record": record,
            }

    def send_traffic_light(
        self,
        state: str,
        target_device: str | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """
        Publish traffic light state command (RED, GREEN, YELLOW).
        Topic: traffic/esp32/control/traffic_light
        """
        clean_state = str(state).strip().upper()
        if clean_state not in self.SUPPORTED_LIGHT_STATES:
            raise ValidationError(f"Invalid traffic light state '{state}'. Supported: {', '.join(sorted(self.SUPPORTED_LIGHT_STATES))}")

        dev = (target_device or self.default_device_id).strip()
        command_id = f"cmd-tl-{uuid.uuid4().hex[:10]}"
        topic = "traffic/esp32/control/traffic_light"
        payload = {
            "command_id": command_id,
            "target_device": dev,
            "command": "SET_TRAFFIC_LIGHT",
            "value": clean_state,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return self._publish_and_record(topic, "traffic_light", payload, dev, db_path)

    def send_led(
        self,
        color: str,
        state: str,
        target_device: str | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """
        Publish LED indicator control (color: RED/YELLOW/GREEN, state: ON/OFF).
        Topic: traffic/esp32/control/led
        """
        clean_color = str(color).strip().upper()
        clean_state = str(state).strip().upper()

        if clean_color not in self.SUPPORTED_LED_COLORS:
            raise ValidationError(f"Invalid LED color '{color}'. Supported: {', '.join(sorted(self.SUPPORTED_LED_COLORS))}")
        if clean_state not in self.SUPPORTED_LED_STATES:
            raise ValidationError(f"Invalid LED state '{state}'. Supported: {', '.join(sorted(self.SUPPORTED_LED_STATES))}")

        dev = (target_device or self.default_device_id).strip()
        command_id = f"cmd-led-{uuid.uuid4().hex[:10]}"
        topic = "traffic/esp32/control/led"
        payload = {
            "command_id": command_id,
            "target_device": dev,
            "command": "SET_LED",
            "color": clean_color,
            "value": clean_state,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return self._publish_and_record(topic, "led", payload, dev, db_path)

    def send_lcd(
        self,
        text: str,
        target_device: str | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """
        Publish text message to edge LCD display.
        Topic: traffic/esp32/control/lcd
        """
        if not text or not isinstance(text, str):
            raise ValidationError("LCD text message must be a non-empty string")

        clean_text = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", text).strip()
        if not clean_text:
            raise ValidationError("LCD text message contains only unprintable characters")
        if len(clean_text) > 80:
            raise ValidationError(f"LCD message length ({len(clean_text)}) exceeds 80 characters maximum")

        dev = (target_device or self.default_device_id).strip()
        command_id = f"cmd-lcd-{uuid.uuid4().hex[:10]}"
        topic = "traffic/esp32/control/lcd"
        payload = {
            "command_id": command_id,
            "target_device": dev,
            "command": "DISPLAY_TEXT",
            "text": clean_text,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return self._publish_and_record(topic, "lcd", payload, dev, db_path)

    def send_barrier(
        self,
        action: str,
        target_device: str | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any]:
        """
        Publish logical servo barrier control (OPEN, CLOSE).
        Topic: traffic/esp32/control/barrier
        Note: Actuation is kept strictly separate from automated violation decisions.
        """
        clean_action = str(action).strip().upper()
        if clean_action not in self.SUPPORTED_BARRIER_ACTIONS:
            raise ValidationError(f"Invalid barrier action '{action}'. Supported: {', '.join(sorted(self.SUPPORTED_BARRIER_ACTIONS))}")

        dev = (target_device or self.default_device_id).strip()
        command_id = f"cmd-barr-{uuid.uuid4().hex[:10]}"
        topic = "traffic/esp32/control/barrier"
        payload = {
            "command_id": command_id,
            "target_device": dev,
            "command": "SET_BARRIER",
            "action": clean_action,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return self._publish_and_record(topic, "barrier", payload, dev, db_path)

    def handle_acknowledgement(self, ack_payload: dict[str, Any], db_path: str | None = None) -> dict[str, Any] | None:
        """Process incoming acknowledgement from traffic/esp32/ack."""
        if not isinstance(ack_payload, dict):
            return None
        c_id = ack_payload.get("command_id") or ack_payload.get("message_id")
        if not c_id:
            return None
        raw_status = str(ack_payload.get("status") or ack_payload.get("state") or "acknowledged").strip().lower()
        if raw_status in ("failed", "error", "rejected"):
            status = "failed"
        else:
            status = "acknowledged"
        return acknowledge_hardware_command(c_id, status=status, response_payload=ack_payload, db_path=db_path)
