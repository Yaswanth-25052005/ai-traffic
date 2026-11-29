"""
Hardware automation controller service for Phase 8: Complete System Integration.

Bridges AI events (vehicle detections, counted crossings, confirmed red-light violations)
with the HardwareCommandController and MQTT messaging.

Safety Policies:
1. Event-based Cooldown: Prevents flooding the edge microcontroller with commands on every frame.
2. Signal Verification: Red-light violation alerts are NEVER dispatched if the signal state was
   UNKNOWN, STALE, or unaligned.
3. Strict Barrier Isolation: The physical or simulated servo barrier MUST NEVER be automatically
   actuated based solely on unverified AI predictions (manual administrator action only).
"""

from datetime import datetime, timezone
import json
import logging
import threading
import time
from typing import Any

from config.config import get_config
from iot.command_controller import HardwareCommandController
from backend.services.exceptions import ValidationError

logger = logging.getLogger(__name__)


class HardwareAutomationController:
    """
    Coordinates automated hardware actions in response to verified AI traffic events.
    """

    def __init__(
        self,
        command_controller: HardwareCommandController | None = None,
        mqtt_service: Any = None,
        enabled: bool | None = None,
        cooldown_sec: float | None = None,
        alert_lcd: bool | None = None,
        alert_led: bool | None = None,
        target_device: str | None = None,
        db_path: str | None = None,
    ):
        cfg = get_config()
        self.enabled = (
            enabled
            if enabled is not None
            else getattr(cfg, "HARDWARE_AUTOMATION_ENABLED", True)
        )
        self.cooldown_sec = (
            cooldown_sec
            if cooldown_sec is not None
            else getattr(cfg, "HARDWARE_AUTOMATION_COOLDOWN_SEC", 5.0)
        )
        self.alert_lcd = (
            alert_lcd
            if alert_lcd is not None
            else getattr(cfg, "HARDWARE_AUTOMATION_ALERT_LCD", True)
        )
        self.alert_led = (
            alert_led
            if alert_led is not None
            else getattr(cfg, "HARDWARE_AUTOMATION_ALERT_LED", True)
        )
        self.target_device = (
            target_device
            or getattr(cfg, "PHYSICAL_DEVICE_ID", None)
            or getattr(cfg, "SIMULATOR_DEVICE_ID", "ESP32_TRAFFIC_01")
        )
        self.violations_topic = getattr(cfg, "MQTT_TOPIC_VIOLATIONS", "traffic/violations")
        self.db_path = db_path

        self._command_controller = command_controller
        self._mqtt_service = mqtt_service

        self._lock = threading.Lock()
        self._last_violation_alert_time: float = 0.0
        self._last_vehicle_alert_time: float = 0.0
        self._last_signal_change_time: float = 0.0
        self._last_signal_state: str | None = None

        # Diagnostic metrics
        self.violation_alerts_count: int = 0
        self.vehicle_alerts_count: int = 0
        self.total_automated_commands: int = 0
        self.suppressed_events_count: int = 0

    def set_command_controller(self, command_controller: HardwareCommandController) -> None:
        """Bind active HardwareCommandController instance."""
        self._command_controller = command_controller

    def set_mqtt_service(self, mqtt_service: Any) -> None:
        """Bind active MQTTService instance."""
        self._mqtt_service = mqtt_service

    def on_violation(
        self,
        violation: dict[str, Any],
        current_time: float | None = None,
        db_path: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Handle a newly confirmed traffic violation event.

        Safety Checks:
        1. If hardware automation is disabled, returns immediately.
        2. If signal_state is UNKNOWN, STALE, or unaligned, NEVER issues violation commands.
        3. Enforces event-based cooldown to avoid rapid repeated actuation.
        """
        if not self.enabled:
            return []

        v_type = str(violation.get("violation_type", "")).strip().lower()
        sig_state = str(violation.get("signal_state", "")).strip().upper()

        # Critical Safety Rule: Never issue violation alert for UNKNOWN signal state
        if v_type == "red_light" and sig_state in ("UNKNOWN", "STALE", "UNALIGNED_VIDEO", "NONE", ""):
            logger.info("Automation: Suppressed red-light violation alert due to unverified signal state (%s)", sig_state)
            with self._lock:
                self.suppressed_events_count += 1
            return []

        now_mono = current_time if current_time is not None else time.monotonic()
        active_db = db_path or self.db_path

        with self._lock:
            # Enforce cooldown window
            if (now_mono - self._last_violation_alert_time) < self.cooldown_sec:
                self.suppressed_events_count += 1
                logger.debug("Automation: Violation alert suppressed by cooldown window (%.2fs remaining)",
                             self.cooldown_sec - (now_mono - self._last_violation_alert_time))
                return []

            self._last_violation_alert_time = now_mono
            self.violation_alerts_count += 1

        dispatched_commands = []
        ctrl = self._command_controller

        # 1. Dispatch LCD Alert
        if self.alert_lcd and ctrl:
            plate = violation.get("plate_number")
            if plate:
                lcd_msg = f"VIOLATION: {plate[:10]}"
            elif v_type == "red_light":
                lcd_msg = "VIOLATION: RED LIGHT"
            else:
                lcd_msg = "VIOLATION DETECTED"

            try:
                res_lcd = ctrl.send_lcd(text=lcd_msg, target_device=self.target_device, db_path=active_db)
                dispatched_commands.append(res_lcd)
                with self._lock:
                    self.total_automated_commands += 1
            except Exception as exc:
                logger.warning("Automation: Failed to dispatch violation LCD command: %s", exc)

        # 2. Dispatch Warning LED Alert (RED ON)
        if self.alert_led and ctrl:
            try:
                res_led = ctrl.send_led(color="RED", state="ON", target_device=self.target_device, db_path=active_db)
                dispatched_commands.append(res_led)
                with self._lock:
                    self.total_automated_commands += 1
            except Exception as exc:
                logger.warning("Automation: Failed to dispatch violation LED command: %s", exc)

        # 3. Publish real-time violation event to MQTT topic (traffic/violations)
        if self._mqtt_service and hasattr(self._mqtt_service, "publish") and self._mqtt_service.is_connected:
            try:
                event_payload = {
                    "event": "violation_detected",
                    "violation_id": violation.get("violation_id") or violation.get("id"),
                    "violation_type": v_type,
                    "plate_number": violation.get("plate_number"),
                    "track_id": violation.get("track_id"),
                    "confidence": violation.get("confidence"),
                    "signal_state": sig_state,
                    "timestamp": violation.get("timestamp") or datetime.now(timezone.utc).isoformat(),
                    "review_status": "pending",
                }
                self._mqtt_service.publish(self.violations_topic, event_payload, qos=1)
                logger.debug("Automation: Published violation event to '%s'", self.violations_topic)
            except Exception as pub_err:
                logger.debug("Automation: Could not publish violation to MQTT topic: %s", pub_err)

        return dispatched_commands

    def on_vehicle_detections(
        self,
        detections: list[dict[str, Any]],
        current_time: float | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Handle presence of tracked vehicles, dispatching periodic roadside LCD advisories.
        Uses a double cooldown period (default: 10s) to avoid distracting drivers.
        """
        if not self.enabled or not self.alert_lcd or not self._command_controller or not detections:
            return None

        now_mono = current_time if current_time is not None else time.monotonic()
        vehicle_cooldown = self.cooldown_sec * 2.0
        active_db = db_path or self.db_path

        with self._lock:
            if (now_mono - self._last_vehicle_alert_time) < vehicle_cooldown:
                return None
            self._last_vehicle_alert_time = now_mono
            self.vehicle_alerts_count += 1

        # Check if any detection has a recognized plate
        detected_plate = None
        for det in detections:
            p = det.get("plate_number") or det.get("recognized_plate")
            if p:
                detected_plate = str(p).strip().upper()
                break

        msg = f"VEHICLE: {detected_plate[:10]}" if detected_plate else "VEHICLE DETECTED"

        try:
            res = self._command_controller.send_lcd(text=msg, target_device=self.target_device, db_path=active_db)
            with self._lock:
                self.total_automated_commands += 1
            return res
        except Exception as exc:
            logger.debug("Automation: Failed to dispatch vehicle LCD message: %s", exc)
            return None

    def on_signal_state_change(
        self,
        new_state: str,
        current_time: float | None = None,
        db_path: str | None = None,
    ) -> dict[str, Any] | None:
        """
        Reflect traffic signal changes to hardware LEDs.
        """
        if not self.enabled or not self.alert_led or not self._command_controller:
            return None

        clean_state = str(new_state).strip().upper()
        if clean_state not in ("RED", "YELLOW", "GREEN"):
            return None

        with self._lock:
            if self._last_signal_state == clean_state:
                return None
            self._last_signal_state = clean_state

        active_db = db_path or self.db_path
        try:
            res = self._command_controller.send_led(color=clean_state, state="ON", target_device=self.target_device, db_path=active_db)
            with self._lock:
                self.total_automated_commands += 1
            return res
        except Exception as exc:
            logger.debug("Automation: Failed to dispatch signal state LED command: %s", exc)
            return None

    def auto_operate_barrier(self, *args, **kwargs):
        """
        Explicitly block automated barrier operations by safety policy.
        """
        raise ValidationError(
            "Automatic servo barrier operation based on unverified AI detection "
            "is strictly prohibited by system safety policy."
        )

    def get_status(self) -> dict[str, Any]:
        """Return diagnostic status of automation rules and metrics."""
        with self._lock:
            return {
                "enabled": self.enabled,
                "cooldown_sec": self.cooldown_sec,
                "alert_lcd": self.alert_lcd,
                "alert_led": self.alert_led,
                "target_device": self.target_device,
                "violation_alerts_count": self.violation_alerts_count,
                "vehicle_alerts_count": self.vehicle_alerts_count,
                "total_automated_commands": self.total_automated_commands,
                "suppressed_events_count": self.suppressed_events_count,
                "last_violation_alert_time": self._last_violation_alert_time,
                "safety_policy": {
                    "auto_barrier_allowed": False,
                    "require_confirmed_signal_for_alerts": True,
                },
            }

    def reset(self) -> None:
        """Reset internal metrics and timers."""
        with self._lock:
            self._last_violation_alert_time = 0.0
            self._last_vehicle_alert_time = 0.0
            self._last_signal_change_time = 0.0
            self._last_signal_state = None
            self.violation_alerts_count = 0
            self.vehicle_alerts_count = 0
            self.total_automated_commands = 0
            self.suppressed_events_count = 0


# Global singleton automation controller instance
_automation_controller: HardwareAutomationController | None = None
_auto_lock = threading.Lock()


def get_automation_controller(
    command_controller: HardwareCommandController | None = None,
    mqtt_service: Any = None,
    db_path: str | None = None,
) -> HardwareAutomationController:
    """Retrieve global singleton hardware automation controller."""
    global _automation_controller
    with _auto_lock:
        if _automation_controller is None:
            _automation_controller = HardwareAutomationController(
                command_controller=command_controller,
                mqtt_service=mqtt_service,
                db_path=db_path,
            )
        else:
            if command_controller is not None:
                _automation_controller.set_command_controller(command_controller)
            if mqtt_service is not None:
                _automation_controller.set_mqtt_service(mqtt_service)
            if db_path is not None:
                _automation_controller.db_path = db_path
        return _automation_controller
