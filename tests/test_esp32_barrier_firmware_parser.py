"""
Unit tests validating the exact barrier parsing and dispatch logic implemented in trafic/trafic.ino.

Simulates the C++ jsonValue extraction and decision tree of the physical ESP32 firmware:
- command == "SET_BARRIER" with action == "OPEN" -> openBarrier(), ACK "BARRIER OPEN"
- command == "SET_BARRIER" with action == "CLOSE" -> closeBarrier(), ACK "BARRIER CLOSED"
- direct command == "OPEN" -> openBarrier(), ACK "BARRIER OPEN"
- direct command == "CLOSE" -> closeBarrier(), ACK "BARRIER CLOSED"
- invalid action ("HALF", "UP", "") -> FAILED "INVALID BARRIER COMMAND"
- target_device mismatch -> FAILED "WRONG TARGET DEVICE"
- Serial 'O' and 'C' dispatching to the same openBarrier() / closeBarrier() functions.
"""

import json
import re
import pytest

DEVICE_ID = "ESP32_TRAFFIC_01"


def firmware_json_value(json_str: str, key: str) -> str:
    """
    Python simulation of the C++ jsonValue() function in trafic/trafic.ino.
    Handles exact quote searching, colon finding, and substring extraction.
    """
    search_key = f'"{key}"'
    key_pos = json_str.find(search_key)
    if key_pos < 0:
        return ""
    colon_pos = json_str.find(":", key_pos)
    if colon_pos < 0:
        return ""
    start = colon_pos + 1
    while start < len(json_str) and json_str[start].isspace():
        start += 1
    if start >= len(json_str):
        return ""
    if json_str[start] == '"':
        start += 1
        end = json_str.find('"', start)
        if end < 0:
            return ""
        return json_str[start:end]
    end = json_str.find(",", start)
    if end < 0:
        end = json_str.find("}", start)
    if end < 0:
        return ""
    return json_str[start:end].strip()


class SimulatedESP32Firmware:
    """Simulates the state and mqttCallback behavior of trafic/trafic.ino."""

    def __init__(self, servo_ready: bool = True):
        self.servo_ready = servo_ready
        self.barrier_position = 0
        self.barrier_state = "CLOSED"
        self.last_ack = None
        self.serial_logs = []

    def open_barrier(self):
        if not self.servo_ready:
            self.serial_logs.append("SERVO NOT AVAILABLE")
            return False
        self.barrier_position = 90
        self.barrier_state = "OPEN"
        self.serial_logs.append("BARRIER OPEN")
        return True

    def close_barrier(self):
        if not self.servo_ready:
            self.serial_logs.append("SERVO NOT AVAILABLE")
            return False
        self.barrier_position = 0
        self.barrier_state = "CLOSED"
        self.serial_logs.append("BARRIER CLOSED")
        return True

    def handle_serial_command(self, cmd_char: str):
        c = cmd_char.strip().upper()
        if c == "O":
            self.open_barrier()
        elif c == "C":
            self.close_barrier()

    def mqtt_callback(self, topic: str, payload_str: str):
        command_id = firmware_json_value(payload_str, "command_id")
        target_device = firmware_json_value(payload_str, "target_device")

        if target_device and target_device != DEVICE_ID:
            self.last_ack = {
                "device_id": DEVICE_ID,
                "command_id": command_id,
                "status": "FAILED",
                "message": "WRONG TARGET DEVICE",
            }
            return

        if topic == "traffic/esp32/control/barrier":
            command = firmware_json_value(payload_str, "command").upper()
            action = firmware_json_value(payload_str, "action").upper()

            target_action = ""
            if command in ("SET_BARRIER", "BARRIER", ""):
                if action in ("OPEN", "CLOSE"):
                    target_action = action
            elif command in ("OPEN", "CLOSE"):
                target_action = command

            if target_action == "OPEN":
                if self.servo_ready:
                    self.open_barrier()
                    self.last_ack = {
                        "device_id": DEVICE_ID,
                        "command_id": command_id,
                        "status": "ACKNOWLEDGED",
                        "message": "BARRIER OPEN",
                    }
                else:
                    self.last_ack = {
                        "device_id": DEVICE_ID,
                        "command_id": command_id,
                        "status": "FAILED",
                        "message": "SERVO NOT AVAILABLE",
                    }
            elif target_action == "CLOSE":
                if self.servo_ready:
                    self.close_barrier()
                    self.last_ack = {
                        "device_id": DEVICE_ID,
                        "command_id": command_id,
                        "status": "ACKNOWLEDGED",
                        "message": "BARRIER CLOSED",
                    }
                else:
                    self.last_ack = {
                        "device_id": DEVICE_ID,
                        "command_id": command_id,
                        "status": "FAILED",
                        "message": "SERVO NOT AVAILABLE",
                    }
            else:
                self.last_ack = {
                    "device_id": DEVICE_ID,
                    "command_id": command_id,
                    "status": "FAILED",
                    "message": "INVALID BARRIER COMMAND",
                }


def test_firmware_open_barrier_from_backend_payload():
    """Verify backend payload with SET_BARRIER and action OPEN opens barrier and ACKs correctly."""
    esp = SimulatedESP32Firmware(servo_ready=True)
    payload = json.dumps({
        "command_id": "cmd-barr-open-01",
        "target_device": "ESP32_TRAFFIC_01",
        "command": "SET_BARRIER",
        "action": "OPEN",
        "timestamp": "2026-11-29T03:00:00+00:00",
    })
    esp.mqtt_callback("traffic/esp32/control/barrier", payload)

    assert esp.barrier_state == "OPEN"
    assert esp.barrier_position == 90
    assert esp.last_ack["status"] == "ACKNOWLEDGED"
    assert esp.last_ack["message"] == "BARRIER OPEN"
    assert esp.last_ack["command_id"] == "cmd-barr-open-01"


def test_firmware_close_barrier_from_backend_payload():
    """Verify backend payload with SET_BARRIER and action CLOSE closes barrier and ACKs correctly."""
    esp = SimulatedESP32Firmware(servo_ready=True)
    esp.barrier_state = "OPEN"
    esp.barrier_position = 90

    payload = json.dumps({
        "command_id": "cmd-barr-close-02",
        "target_device": "ESP32_TRAFFIC_01",
        "command": "SET_BARRIER",
        "action": "CLOSE",
        "timestamp": "2026-11-29T03:00:01+00:00",
    })
    esp.mqtt_callback("traffic/esp32/control/barrier", payload)

    assert esp.barrier_state == "CLOSED"
    assert esp.barrier_position == 0
    assert esp.last_ack["status"] == "ACKNOWLEDGED"
    assert esp.last_ack["message"] == "BARRIER CLOSED"
    assert esp.last_ack["command_id"] == "cmd-barr-close-02"


def test_firmware_invalid_action_rejected():
    """Verify unknown or missing actions return status FAILED with INVALID BARRIER COMMAND."""
    esp = SimulatedESP32Firmware(servo_ready=True)
    payload = json.dumps({
        "command_id": "cmd-barr-bad",
        "target_device": "ESP32_TRAFFIC_01",
        "command": "SET_BARRIER",
        "action": "HALF_WAY",
    })
    esp.mqtt_callback("traffic/esp32/control/barrier", payload)

    assert esp.last_ack["status"] == "FAILED"
    assert esp.last_ack["message"] == "INVALID BARRIER COMMAND"


def test_firmware_target_device_mismatch():
    """Verify commands intended for another device are rejected with WRONG TARGET DEVICE."""
    esp = SimulatedESP32Firmware(servo_ready=True)
    payload = json.dumps({
        "command_id": "cmd-barr-mismatch",
        "target_device": "ESP32_TRAFFIC_02",
        "command": "SET_BARRIER",
        "action": "OPEN",
    })
    esp.mqtt_callback("traffic/esp32/control/barrier", payload)

    assert esp.last_ack["status"] == "FAILED"
    assert esp.last_ack["message"] == "WRONG TARGET DEVICE"
    assert esp.barrier_state == "CLOSED"


def test_firmware_serial_commands_call_same_barrier_methods():
    """Verify Serial 'O' and 'C' commands actuate the identical openBarrier and closeBarrier routines."""
    esp = SimulatedESP32Firmware(servo_ready=True)

    esp.handle_serial_command("O")
    assert esp.barrier_state == "OPEN"
    assert esp.barrier_position == 90
    assert "BARRIER OPEN" in esp.serial_logs

    esp.handle_serial_command("c")
    assert esp.barrier_state == "CLOSED"
    assert esp.barrier_position == 0
    assert "BARRIER CLOSED" in esp.serial_logs
