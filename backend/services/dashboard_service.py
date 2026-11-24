"""
Dashboard aggregation service for high-level monitoring metrics and analytics.
"""

from database.db import get_db

SUPPORTED_TYPES = ["red_light", "no_helmet", "triple_riding", "overspeeding"]
SUPPORTED_STATUSES = ["pending", "approved", "rejected"]


def get_dashboard_stats() -> dict:
    """
    Compute aggregated statistics for dashboard summary cards and visual analytics.
    Returns zero counts gracefully if database tables are empty.
    """
    db = get_db()
    cursor = db.cursor()

    # Total counts
    cursor.execute("SELECT COUNT(*) FROM vehicles;")
    total_vehicles = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM violations;")
    total_violations = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM violations WHERE review_status = 'pending';")
    pending_violations = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM violations WHERE review_status = 'approved';")
    approved_violations = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM violations WHERE review_status = 'rejected';")
    rejected_violations = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM sensor_events;")
    total_sensors = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM evidence;")
    total_evidence = cursor.fetchone()[0]

    # Breakdown by violation type
    cursor.execute("SELECT violation_type, COUNT(*) FROM violations GROUP BY violation_type;")
    type_counts = {row[0]: row[1] for row in cursor.fetchall()}
    violations_by_type = {vtype: type_counts.get(vtype, 0) for vtype in SUPPORTED_TYPES}

    # Breakdown by review status
    violations_by_status = {
        "pending": pending_violations,
        "approved": approved_violations,
        "rejected": rejected_violations,
    }

    # Recent activity: violations grouped by date (last 7 recorded distinct dates)
    cursor.execute(
        """
        SELECT substr(timestamp, 1, 10) as vdate, COUNT(*)
        FROM violations
        GROUP BY vdate
        ORDER BY vdate DESC
        LIMIT 7;
        """
    )
    activity_rows = cursor.fetchall()
    recent_activity = [{"date": r[0], "count": r[1]} for r in reversed(activity_rows)]

    return {
        "vehicles_count": total_vehicles,
        "violations_total": total_violations,
        "violations_pending": pending_violations,
        "violations_approved": approved_violations,
        "violations_rejected": rejected_violations,
        "sensor_events_total": total_sensors,
        "evidence_total": total_evidence,
        "violations_by_type": violations_by_type,
        "violations_by_status": violations_by_status,
        "recent_activity": recent_activity,
    }
