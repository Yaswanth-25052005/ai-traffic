"""
Vehicle speed estimation service based on dual IR sensor transit times.

Calculates estimated speed across two physical/simulated infrared beam sensors:
IR1 (entry detector) and IR2 (exit detector) with a known baseline separation.
"""

from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any

from config.config import get_config

logger = logging.getLogger(__name__)


class SpeedEstimator:
    """
    Thread-safe dual-beam IR transit timer and vehicle speed estimator.
    
    Calculation:
        speed_mps  = distance_meters / time_difference_seconds
        speed_kmph = speed_mps * 3.6
    """

    def __init__(self, distance_meters: float | None = None, timeout_sec: float = 15.0):
        """
        :param distance_meters: Physical separation between IR1 and IR2 (meters)
        :param timeout_sec: Maximum valid transit window before clearing orphan entries
        """
        cfg = get_config()
        self.distance_meters = (
            distance_meters if distance_meters is not None
            else getattr(cfg, "MQTT_IR_SEPARATION_METERS", 5.0)
        )
        self.timeout_sec = timeout_sec
        self._lock = threading.Lock()

        # In-flight vehicle transits: device_id -> {"t1_mono": float, "t1_iso": str}
        self._active_transits: dict[str, dict[str, Any]] = {}

        # Counters and metrics
        self.ir1_count = 0
        self.ir2_count = 0
        self.speed_estimates_count = 0
        self.last_speed_kmph: float | None = None
        self.last_transit_time_sec: float | None = None
        self.last_event_time: str | None = None

    def process_ir_event(
        self,
        sensor: str,
        value: str,
        device_id: str = "ESP32_01",
        timestamp: str | None = None,
        mono_time: float | None = None,
        timestamp_ms: int | float | None = None,
    ) -> dict[str, Any]:
        """
        Process an incoming IR sensor event and update speed estimation state.

        :param sensor: 'ir1' (entry) or 'ir2' (exit)
        :param value: 'ACTIVE' (beam broken) or 'CLEARED' (beam restored)
        :param device_id: Originating edge device ID
        :param timestamp: Optional ISO8601 string of event time
        :param mono_time: Optional monotonic clock float (for deterministic tests)
        :param timestamp_ms: Optional hardware millisecond timer from physical ESP32
        :return: Result dictionary describing event status and calculated speed
        """
        clean_sensor = str(sensor).strip().lower()
        clean_value = str(value).strip().upper()
        now_mono = mono_time if mono_time is not None else time.monotonic()
        now_iso = timestamp or datetime.now(timezone.utc).isoformat()
        is_hw = timestamp_ms is not None

        with self._lock:
            self.last_event_time = now_iso

            # For IR2 exit events, preserve this device's active transit (even if expired)
            # so we can explicitly distinguish 'timed_out' from 'orphan_exit'.
            if clean_sensor in ("ir2", "sensor_ir2"):
                stale_keys = [
                    k for k, v in self._active_transits.items()
                    if k != device_id and (now_mono - v["t1_mono"]) > self.timeout_sec
                ]
                for k in stale_keys:
                    self._active_transits.pop(k, None)
            else:
                self._purge_stale_transits(now_mono)

            # -------------------------------------------------------------
            # A. IR1 (ENTRY SENSOR)
            # -------------------------------------------------------------
            if clean_sensor in ("ir1", "sensor_ir1"):
                if clean_value == "ACTIVE":
                    self.ir1_count += 1
                    self._active_transits[device_id] = {
                        "t1_mono": now_mono,
                        "t1_iso": now_iso,
                        "t1_ms": timestamp_ms,
                        "device_id": device_id,
                    }
                    logger.debug("IR1 entry detected on device %s at %.3f (ms: %s)", device_id, now_mono, timestamp_ms)
                    return {
                        "status": "entry_recorded",
                        "sensor": "ir1",
                        "device_id": device_id,
                        "timestamp": now_iso,
                        "timestamp_ms": timestamp_ms,
                        "speed_kmph": None,
                        "is_simulated": not is_hw,
                    }
                else:
                    return {
                        "status": "beam_cleared",
                        "sensor": "ir1",
                        "device_id": device_id,
                        "timestamp": now_iso,
                        "timestamp_ms": timestamp_ms,
                        "is_simulated": not is_hw,
                    }

            # -------------------------------------------------------------
            # B. IR2 (EXIT SENSOR)
            # -------------------------------------------------------------
            elif clean_sensor in ("ir2", "sensor_ir2"):
                if clean_value == "ACTIVE":
                    self.ir2_count += 1
                    active = self._active_transits.pop(device_id, None)

                    if not active:
                        logger.warning("IR2 exit detected without preceding IR1 on device %s (orphan event)", device_id)
                        return {
                            "status": "orphan_exit",
                            "sensor": "ir2",
                            "device_id": device_id,
                            "timestamp": now_iso,
                            "timestamp_ms": timestamp_ms,
                            "speed_kmph": None,
                            "is_simulated": not is_hw,
                            "message": "IR2 triggered without preceding IR1 entry event",
                        }

                    t1_mono = active["t1_mono"]
                    t1_ms = active.get("t1_ms")
                    use_hw_time = (t1_ms is not None and timestamp_ms is not None)

                    if use_hw_time:
                        t1_m = float(t1_ms)
                        t2_m = float(timestamp_ms)
                        # Handle ESP32 millis() 32-bit unsigned rollover (~49.7 days)
                        if t2_m < t1_m and t1_m > 4290000000:
                            delta_ms = (t2_m + 0x100000000) - t1_m
                        else:
                            delta_ms = t2_m - t1_m
                        dt = delta_ms / 1000.0
                    else:
                        dt = now_mono - t1_mono

                    # Validate delta time
                    if dt <= 0.0:
                        logger.warning("Invalid negative or zero transit duration (%.3f s) on device %s", dt, device_id)
                        return {
                            "status": "invalid_timing",
                            "sensor": "ir2",
                            "device_id": device_id,
                            "time_diff_sec": dt,
                            "speed_kmph": None,
                            "is_simulated": not use_hw_time,
                            "message": "Time difference between IR1 and IR2 was zero or negative",
                        }

                    if dt > self.timeout_sec:
                        logger.warning("Transit duration (%.2f s) exceeded timeout (%.2f s) on %s", dt, self.timeout_sec, device_id)
                        return {
                            "status": "timed_out",
                            "sensor": "ir2",
                            "device_id": device_id,
                            "time_diff_sec": round(dt, 3),
                            "speed_kmph": None,
                            "is_simulated": not use_hw_time,
                            "message": "Vehicle transit duration exceeded valid physical window",
                        }

                    # Physical speed calculation
                    speed_mps = self.distance_meters / dt
                    speed_kmph = speed_mps * 3.6

                    self.speed_estimates_count += 1
                    self.last_speed_kmph = round(speed_kmph, 1)
                    self.last_transit_time_sec = round(dt, 3)

                    logger.info(
                        "ESTIMATED SPEED: %.1f km/h (%.2f m/s, elapsed: %.3fs, distance: %.1fm) [%s]",
                        self.last_speed_kmph,
                        speed_mps,
                        dt,
                        self.distance_meters,
                        "PHYSICAL_HARDWARE" if use_hw_time else "SIMULATED",
                    )

                    return {
                        "status": "calculated",
                        "sensor": "ir2",
                        "device_id": device_id,
                        "speed_mps": round(speed_mps, 2),
                        "speed_kmph": round(speed_kmph, 1),
                        "time_diff_sec": round(dt, 3),
                        "distance_meters": self.distance_meters,
                        "is_simulated": not use_hw_time,
                        "timestamp": now_iso,
                        "timestamp_ms": timestamp_ms,
                    }
                else:
                    return {
                        "status": "beam_cleared",
                        "sensor": "ir2",
                        "device_id": device_id,
                        "timestamp": now_iso,
                        "timestamp_ms": timestamp_ms,
                        "is_simulated": not is_hw,
                    }

            # -------------------------------------------------------------
            # C. UNKNOWN SENSOR
            # -------------------------------------------------------------
            else:
                return {
                    "status": "unknown_sensor",
                    "sensor": clean_sensor,
                    "device_id": device_id,
                    "is_simulated": True,
                }

    def _purge_stale_transits(self, now_mono: float) -> None:
        """Purge any pending vehicle transits that exceeded timeout."""
        stale_keys = [
            k for k, v in self._active_transits.items()
            if (now_mono - v["t1_mono"]) > self.timeout_sec
        ]
        for k in stale_keys:
            self._active_transits.pop(k, None)

    def get_stats(self) -> dict[str, Any]:
        """Return current IR sensor metrics and active estimation state."""
        with self._lock:
            return {
                "distance_meters": self.distance_meters,
                "ir1_count": self.ir1_count,
                "ir2_count": self.ir2_count,
                "speed_estimates_count": self.speed_estimates_count,
                "last_speed_kmph": self.last_speed_kmph,
                "last_transit_time_sec": self.last_transit_time_sec,
                "active_transits_count": len(self._active_transits),
                "last_event_time": self.last_event_time,
                "is_simulated": True,
            }

    def reset(self) -> None:
        """Reset internal counts and in-flight transit state."""
        with self._lock:
            self._active_transits.clear()
            self.ir1_count = 0
            self.ir2_count = 0
            self.speed_estimates_count = 0
            self.last_speed_kmph = None
            self.last_transit_time_sec = None
            self.last_event_time = None

