"""
Database seeding script for Smart Traffic Violation Detection System.

Populates initial demonstration vehicle records if the vehicles table is empty.
Idempotent: running multiple times does not produce duplicates or overwrite data.
"""

import sys
import logging
from pathlib import Path

# Add project root to sys.path if running as standalone script
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.db import get_db, init_db
from backend.services.vehicle_service import get_all_vehicles, create_vehicle

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s]: %(message)s")
logger = logging.getLogger("seed")

SAMPLE_VEHICLES = [
    {
        "plate_number": "DL-01-AB-1234",
        "vehicle_type": "car",
        "owner_name": "Amit Sharma",
        "vehicle_model": "Hyundai Creta",
        "color": "White",
    },
    {
        "plate_number": "KA-05-MJ-5678",
        "vehicle_type": "motorcycle",
        "owner_name": "Priya Nair",
        "vehicle_model": "Yamaha FZ",
        "color": "Black",
    },
    {
        "plate_number": "MH-12-DE-9012",
        "vehicle_type": "bus",
        "owner_name": "City Transit Ltd",
        "vehicle_model": "Tata Starbus",
        "color": "Yellow",
    },
    {
        "plate_number": "TS-09-EA-3456",
        "vehicle_type": "scooter",
        "owner_name": "Sneha Reddy",
        "vehicle_model": "Honda Activa",
        "color": "Grey",
    },
    {
        "plate_number": "TN-07-BZ-7890",
        "vehicle_type": "truck",
        "owner_name": "Logistics Express Co",
        "vehicle_model": "Ashok Leyland 1618",
        "color": "Blue",
    },
]


def seed_database(db_path: Path | str | None = None) -> int:
    """
    Seed demo vehicle records only if the database currently has zero vehicles.
    
    :param db_path: Optional path to target database
    :return: Number of vehicles inserted
    """
    init_db(db_path=db_path)

    existing = get_all_vehicles()
    if existing:
        logger.info("Database already contains %d vehicle record(s). Skipping seed.", len(existing))
        return 0

    inserted_count = 0
    for v in SAMPLE_VEHICLES:
        create_vehicle(v)
        inserted_count += 1
        logger.info("Seeded vehicle: %s (%s - %s)", v["plate_number"], v["vehicle_type"], v["owner_name"])

    logger.info("Successfully seeded %d demonstration vehicle(s).", inserted_count)
    return inserted_count


if __name__ == "__main__":
    seed_database()
