"""
Backend services package initialization.
"""
from backend.services.exceptions import (
    ServiceError,
    ValidationError,
    ResourceNotFoundError,
    DuplicateResourceError,
    ResourceConflictError,
)
from backend.services.vehicle_service import (
    get_all_vehicles,
    get_vehicle_by_id,
    get_vehicle_by_plate,
    create_vehicle,
    update_vehicle,
    delete_vehicle,
)
from backend.services.violation_service import (
    get_all_violations,
    get_violation_by_id,
    create_violation,
    update_violation_status,
)
from backend.services.sensor_service import (
    get_all_sensor_events,
    create_sensor_event,
)
from backend.services.evidence_service import (
    get_all_evidence,
    get_evidence_by_id,
    create_evidence,
)
from backend.services.dashboard_service import get_dashboard_stats

__all__ = [
    "ServiceError",
    "ValidationError",
    "ResourceNotFoundError",
    "DuplicateResourceError",
    "ResourceConflictError",
    "get_all_vehicles",
    "get_vehicle_by_id",
    "get_vehicle_by_plate",
    "create_vehicle",
    "update_vehicle",
    "delete_vehicle",
    "get_all_violations",
    "get_violation_by_id",
    "create_violation",
    "update_violation_status",
    "get_all_sensor_events",
    "create_sensor_event",
    "get_all_evidence",
    "get_evidence_by_id",
    "create_evidence",
    "get_dashboard_stats",
]
