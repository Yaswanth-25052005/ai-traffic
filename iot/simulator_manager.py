"""
Safe process manager for the ESP32 Hardware Simulator.

Provides strictly controlled process start, stop, and status monitoring
without arbitrary shell execution or unsafe system calls.
"""

from datetime import datetime, timezone
import logging
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

from config.config import get_config

logger = logging.getLogger(__name__)

SIMULATOR_SCRIPT = Path(__file__).resolve().parent / "esp32_simulator.py"


class SimulatorManager:
    """
    Thread-safe process manager for running the ESP32 simulator in the background.
    """

    def __init__(self):
        cfg = get_config()
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._start_time: float | None = None
        self._device_id: str = getattr(cfg, "SIMULATOR_DEVICE_ID", "SIMULATOR_ESP32_01")
        self._host: str = getattr(cfg, "MQTT_BROKER", "127.0.0.1")
        self._port: int = getattr(cfg, "MQTT_PORT", 1883)

    def is_running(self) -> bool:
        """Check if the simulator subprocess is currently alive."""
        with self._lock:
            if self._process is None:
                return False
            ret = self._process.poll()
            if ret is not None:
                self._process = None
                self._start_time = None
                return False
            return True

    @property
    def pid(self) -> int | None:
        """Return PID of active simulator subprocess or None."""
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                return self._process.pid
            return None

    def start(
        self,
        host: str | None = None,
        port: int | None = None,
        device_id: str | None = None,
        interval: float | None = None,
    ) -> dict[str, Any]:
        """
        Safely start the simulator subprocess using strict parameter lists.
        """
        cfg = get_config()
        t_host = str(host or getattr(cfg, "MQTT_BROKER", "127.0.0.1")).strip()
        t_port = int(port or getattr(cfg, "MQTT_PORT", 1883))
        t_device = str(device_id or getattr(cfg, "SIMULATOR_DEVICE_ID", "SIMULATOR_ESP32_01")).strip()
        t_interval = float(interval if interval is not None else 8.0)

        # Validate arguments strictly
        if not (1 <= t_port <= 65535):
            return {"success": False, "error": f"Invalid port {t_port}"}
        if t_interval < 1.0:
            t_interval = 1.0

        with self._lock:
            if self._process is not None and self._process.poll() is None:
                logger.info("Simulator already running with PID %d", self._process.pid)
                return {
                    "success": True,
                    "message": "Simulator is already running",
                    "pid": self._process.pid,
                    "device_id": self._device_id,
                    "is_running": True,
                }

            cmd = [
                sys.executable,
                str(SIMULATOR_SCRIPT),
                "--host", t_host,
                "--port", str(t_port),
                "--device-id", t_device,
                "--interval", str(t_interval),
            ]

            try:
                # Spawn subprocess safely without shell
                self._process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
                self._start_time = time.time()
                self._device_id = t_device
                self._host = t_host
                self._port = t_port

                logger.info("Started ESP32 Simulator subprocess PID %d for device '%s'", self._process.pid, t_device)
                return {
                    "success": True,
                    "message": "ESP32 Simulator started successfully",
                    "pid": self._process.pid,
                    "device_id": t_device,
                    "host": t_host,
                    "port": t_port,
                    "is_running": True,
                }
            except Exception as exc:
                logger.error("Failed to start simulator subprocess: %s", exc)
                return {"success": False, "error": str(exc), "is_running": False}

    def stop(self) -> dict[str, Any]:
        """Safely terminate the simulator subprocess."""
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self._process = None
                self._start_time = None
                return {"success": True, "message": "Simulator is not running", "is_running": False}

            pid = self._process.pid
            try:
                self._process.terminate()
                try:
                    self._process.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait(timeout=1.0)
                logger.info("Terminated ESP32 Simulator PID %d", pid)
            except Exception as exc:
                logger.warning("Error stopping simulator PID %d: %s", pid, exc)
            finally:
                self._process = None
                self._start_time = None

            return {"success": True, "message": f"Simulator PID {pid} stopped", "is_running": False}

    def get_status(self) -> dict[str, Any]:
        """Return running state of simulator."""
        alive = self.is_running()
        uptime = int(time.time() - self._start_time) if (alive and self._start_time) else 0
        return {
            "is_running": alive,
            "pid": self._process.pid if alive and self._process else None,
            "uptime_sec": uptime,
            "device_id": self._device_id if alive else None,
            "broker_host": self._host if alive else None,
            "broker_port": self._port if alive else None,
        }


# Global singleton manager
_sim_manager: SimulatorManager | None = None
_manager_lock = threading.Lock()

# Alias for Phase 8 integration tests
SimulatorProcessManager = SimulatorManager


def get_simulator_manager() -> SimulatorManager:
    global _sim_manager
    with _manager_lock:
        if _sim_manager is None:
            _sim_manager = SimulatorManager()
        return _sim_manager
