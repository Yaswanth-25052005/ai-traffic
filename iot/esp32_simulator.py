"""
ESP32 Hardware Simulator for Smart Traffic Violation Detection System (Phase 7).

Simulates physical ESP32 edge microcontroller hardware behavior over local MQTT:
- Publishes device heartbeat & telemetry to 'traffic/esp32/status' and 'traffic/esp32/telemetry'
- Simulates dual IR vehicle passage (IR1 enter -> IR2 exit -> beam cleared)
- Simulates traffic signal light transitions to 'traffic/esp32/sensor/traffic_light'
- Subscribes to actuator controls ('traffic/esp32/control/*')
- Displays received commands and publishes acknowledgements to 'traffic/esp32/ack'
- Graceful shutdown with Last Will and Testament (LWT)
"""

import argparse
from datetime import datetime, timezone
import json
import logging
import os
import random
import signal
import sys
import time
import uuid

import paho.mqtt.client as mqtt

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [ESP32-SIM] [%(levelname)s]: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("ESP32Simulator")


class ESP32Simulator:
    """
    Simulates physical ESP32 microcontroller with Wi-Fi / MQTT edge connectivity.
    """

    TOPIC_STATUS = "traffic/esp32/status"
    TOPIC_IR1 = "traffic/esp32/sensor/ir1"
    TOPIC_IR2 = "traffic/esp32/sensor/ir2"
    TOPIC_TRAFFIC_LIGHT = "traffic/esp32/sensor/traffic_light"
    TOPIC_TELEMETRY = "traffic/esp32/telemetry"
    TOPIC_ACK = "traffic/esp32/ack"

    TOPIC_CONTROL_LIGHT = "traffic/esp32/control/traffic_light"
    TOPIC_CONTROL_LED = "traffic/esp32/control/led"
    TOPIC_CONTROL_LCD = "traffic/esp32/control/lcd"
    TOPIC_CONTROL_BARRIER = "traffic/esp32/control/barrier"

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 1883,
        device_id: str = "SIMULATOR_ESP32_01",
        interval_sec: float = 8.0,
        distance_meters: float = 5.0,
        firmware_version: str = "ESP32-CAM-v1.4.2",
    ):
        self.host = host
        self.port = port
        self.device_id = device_id
        self.interval_sec = interval_sec
        self.distance_meters = distance_meters
        self.firmware_version = firmware_version
        self.ip_address = f"192.168.1.{random.randint(100, 200)}"

        self.running = False
        self.is_connected = False
        self.client: mqtt.Client | None = None
        self.start_time = time.time()

        # Simulated state
        self.current_light_state = "GREEN"
        self.led_states = {"RED": "OFF", "YELLOW": "OFF", "GREEN": "ON"}
        self.barrier_state = "CLOSED"
        self.lcd_text = "SYSTEM READY"

    def _create_client(self) -> mqtt.Client:
        """Create MQTT client with Last Will and Testament."""
        if hasattr(mqtt, "CallbackAPIVersion"):
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sim_{self.device_id}_{uuid.uuid4().hex[:6]}")
        else:
            client = mqtt.Client(client_id=f"sim_{self.device_id}_{uuid.uuid4().hex[:6]}")

        # Configure LWT to notify backend if simulator process crashes unexpectedly
        lwt_payload = json.dumps({
            "device_id": self.device_id,
            "event": "status",
            "value": "OFFLINE",
            "reason": "lwt_disconnect",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        client.will_set(self.TOPIC_STATUS, lwt_payload, qos=1, retain=False)

        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        return client

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        is_success = (reason_code == 0) if not hasattr(reason_code, "is_failure") else not reason_code.is_failure
        if is_success:
            self.is_connected = True
            logger.info("Connected to local MQTT broker at %s:%d as device '%s'", self.host, self.port, self.device_id)

            # Subscribe to hardware actuation commands
            control_topics = [
                (self.TOPIC_CONTROL_LIGHT, 1),
                (self.TOPIC_CONTROL_LED, 1),
                (self.TOPIC_CONTROL_LCD, 1),
                (self.TOPIC_CONTROL_BARRIER, 1),
            ]
            client.subscribe(control_topics)
            logger.info("Listening on control topics: %s", [t[0] for t in control_topics])

            # Publish Online status
            self.publish_status("ONLINE")

            # Publish initial traffic light state
            self.publish_traffic_light(self.current_light_state)
        else:
            logger.warning("Connection to MQTT broker failed with reason: %s", reason_code)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None):
        self.is_connected = False
        logger.warning("Disconnected from MQTT broker (code: %s)", reason_code)

    def _on_message(self, client, userdata, msg):
        """Process received hardware control commands and publish acknowledgements."""
        topic = msg.topic
        raw = msg.payload.decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            logger.warning("Received invalid JSON payload on '%s': %s", topic, raw[:80])
            return

        cmd_id = data.get("command_id") or data.get("message_id") or "unknown"
        logger.info("COMMAND RECEIVED on '%s': %s", topic, json.dumps(data))

        ack_status = "executed"

        if topic == self.TOPIC_CONTROL_LIGHT:
            new_state = str(data.get("value", "")).upper()
            if new_state in ("RED", "GREEN", "YELLOW"):
                self.current_light_state = new_state
                logger.info("[ACTUATOR] Traffic light switched to: %s", self.current_light_state)
                # Confirm new state back to telemetry
                self.publish_traffic_light(self.current_light_state)
            else:
                ack_status = "failed"

        elif topic == self.TOPIC_CONTROL_LED:
            color = str(data.get("color", "")).upper()
            state = str(data.get("value", "")).upper()
            if color in self.led_states and state in ("ON", "OFF"):
                self.led_states[color] = state
                logger.info("[ACTUATOR] LED %s switched %s", color, state)
            else:
                ack_status = "failed"

        elif topic == self.TOPIC_CONTROL_LCD:
            text = str(data.get("text", "")).strip()
            if text:
                self.lcd_text = text[:80]
                logger.info("[ACTUATOR] LCD Display text updated: '%s'", self.lcd_text)
            else:
                ack_status = "failed"

        elif topic == self.TOPIC_CONTROL_BARRIER:
            cmd = str(data.get("command", "")).upper()
            act = str(data.get("action", "")).upper()
            action = act if act in ("OPEN", "CLOSE") else (cmd if cmd in ("OPEN", "CLOSE") else "")
            if action in ("OPEN", "CLOSE"):
                self.barrier_state = "OPEN" if action == "OPEN" else "CLOSED"
                logger.info("[ACTUATOR] Servo barrier moved to: %s", self.barrier_state)
            else:
                ack_status = "failed"

        # Publish acknowledgement message
        self.publish_ack(cmd_id, status=ack_status)

    def publish_status(self, status: str = "ONLINE"):
        payload = {
            "device_id": self.device_id,
            "event": "status",
            "value": status,
            "ip_address": self.ip_address,
            "firmware": self.firmware_version,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.publish(self.TOPIC_STATUS, payload)

    def publish_traffic_light(self, state: str):
        payload = {
            "device_id": self.device_id,
            "event": "traffic_light_state",
            "value": state,
            "message_id": f"tl-{uuid.uuid4().hex[:8]}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.publish(self.TOPIC_TRAFFIC_LIGHT, payload)

    def publish_telemetry(self):
        uptime = int(time.time() - self.start_time)
        payload = {
            "device_id": self.device_id,
            "event": "telemetry",
            "uptime_sec": uptime,
            "free_heap_bytes": random.randint(220000, 260000),
            "wifi_rssi_dbm": random.randint(-65, -45),
            "ip_address": self.ip_address,
            "firmware": self.firmware_version,
            "light_state": self.current_light_state,
            "barrier_state": self.barrier_state,
            "lcd_text": self.lcd_text,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.publish(self.TOPIC_TELEMETRY, payload)

    def publish_ack(self, command_id: str, status: str = "executed"):
        payload = {
            "device_id": self.device_id,
            "event": "ack",
            "command_id": command_id,
            "status": status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.publish(self.TOPIC_ACK, payload)

    def simulate_vehicle_transit(self, speed_kmph: float | None = None):
        """Simulate realistic dual-beam vehicle passage."""
        sim_speed = speed_kmph if speed_kmph is not None else random.uniform(25.0, 65.0)
        speed_mps = sim_speed / 3.6
        transit_sec = self.distance_meters / speed_mps
        msg_id = uuid.uuid4().hex[:8]

        logger.info("Vehicle entering detection zone (simulated speed: %.1f km/h, transit: %.3fs)...", sim_speed, transit_sec)

        # 1. IR1 Beam Broken
        t_enter = datetime.now(timezone.utc).isoformat()
        self.publish(self.TOPIC_IR1, {
            "device_id": self.device_id,
            "event": "ir_enter",
            "sensor": "ir1",
            "value": "ACTIVE",
            "message_id": f"ir1-{msg_id}",
            "timestamp": t_enter,
        })

        # 2. Transit delay
        time.sleep(transit_sec)

        # 3. IR2 Beam Broken
        t_exit = datetime.now(timezone.utc).isoformat()
        self.publish(self.TOPIC_IR2, {
            "device_id": self.device_id,
            "event": "ir_exit",
            "sensor": "ir2",
            "value": "ACTIVE",
            "message_id": f"ir2-{msg_id}",
            "timestamp": t_exit,
        })

        # 4. Short vehicle clear delay
        time.sleep(0.15)
        self.publish(self.TOPIC_IR1, {
            "device_id": self.device_id,
            "event": "beam_cleared",
            "sensor": "ir1",
            "value": "CLEARED",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        self.publish(self.TOPIC_IR2, {
            "device_id": self.device_id,
            "event": "beam_cleared",
            "sensor": "ir2",
            "value": "CLEARED",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        logger.info("Vehicle passed detection zone. IR beams restored.")

    def publish(self, topic: str, payload: dict):
        if not self.is_connected or not self.client:
            return False
        try:
            self.client.publish(topic, json.dumps(payload), qos=1)
            return True
        except Exception as exc:
            logger.debug("Publish failure on %s: %s", topic, exc)
            return False

    def start(self):
        """Start the simulator loop."""
        self.running = True
        self.client = self._create_client()

        logger.info("Starting ESP32 Hardware Simulator (Device ID: %s)...", self.device_id)
        logger.info("Connecting to MQTT broker %s:%d...", self.host, self.port)

        try:
            self.client.connect(self.host, self.port, keepalive=60)
            self.client.loop_start()
        except Exception as exc:
            logger.error("Failed to connect to local MQTT broker at %s:%d: %s", self.host, self.port, exc)
            logger.error("Please verify that Mosquitto is installed and running on port %d.", self.port)
            self.running = False
            return False

        logger.info("ESP32 Simulator started successfully. Press Ctrl+C to terminate.")

        last_transit_time = time.time()
        last_telemetry_time = time.time()

        try:
            while self.running:
                now = time.time()

                # Periodic vehicle transit simulation
                if now - last_transit_time >= self.interval_sec:
                    if self.is_connected:
                        self.simulate_vehicle_transit()
                    last_transit_time = time.time()

                # Periodic telemetry publish (every 10s)
                if now - last_telemetry_time >= 10.0:
                    if self.is_connected:
                        self.publish_telemetry()
                    last_telemetry_time = time.time()

                time.sleep(0.2)

        except KeyboardInterrupt:
            logger.info("Termination signal received. Shutting down...")
        finally:
            self.stop()
        return True

    def stop(self):
        """Gracefully disconnect."""
        self.running = False
        if self.client and self.is_connected:
            try:
                self.publish_status("OFFLINE")
                time.sleep(0.3)
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass
        self.is_connected = False
        logger.info("ESP32 Simulator terminated cleanly.")


def main():
    parser = argparse.ArgumentParser(description="ESP32 Edge Hardware MQTT Simulator")
    parser.add_argument("--host", default=os.getenv("MQTT_BROKER", "127.0.0.1"), help="MQTT broker host")
    parser.add_argument("--port", type=int, default=int(os.getenv("MQTT_PORT", 1883)), help="MQTT broker port")
    parser.add_argument("--device-id", default=os.getenv("SIMULATOR_DEVICE_ID", "SIMULATOR_ESP32_01"), help="Simulated device ID")
    parser.add_argument("--interval", type=float, default=8.0, help="Transit simulation interval in seconds")
    parser.add_argument("--distance", type=float, default=5.0, help="Physical distance between IR1 and IR2 (meters)")

    args = parser.parse_args()

    sim = ESP32Simulator(
        host=args.host,
        port=args.port,
        device_id=args.device_id,
        interval_sec=args.interval,
        distance_meters=args.distance,
    )

    def sig_handler(sig, frame):
        logger.info("Signal received, stopping simulator...")
        sim.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, sig_handler)
    signal.signal(signal.SIGTERM, sig_handler)

    sim.start()


if __name__ == "__main__":
    main()
