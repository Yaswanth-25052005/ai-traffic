"""
API tests for sensor events and evidence metadata.
"""

def test_sensor_events_lifecycle(api_client):
    """Test recording and querying sensor event telemetry."""
    # Valid sensor event
    payload = {
        "sensor_id": "esp32-junction-north",
        "sensor_type": "traffic_light",
        "event_value": "RED",
        "source": "esp32_hardware",
        "raw_payload": {"state": "RED", "duration_sec": 30},
    }
    res_create = api_client.post("/api/sensors/events", json=payload)
    assert res_create.status_code == 201
    data = res_create.get_json()["data"]
    assert data["sensor_type"] == "traffic_light"
    assert data["source"] == "esp32_hardware"
    assert "received_at" in data

    # Default source to simulation
    res_sim = api_client.post("/api/sensors/events", json={"sensor_type": "ir_vehicle", "event_value": "TRIGGER"})
    assert res_sim.status_code == 201
    assert res_sim.get_json()["data"]["source"] == "simulation"

    # Invalid sensor type -> 400
    res_inv = api_client.post("/api/sensors/events", json={"sensor_type": "radar_dish"})
    assert res_inv.status_code == 400
    assert "Invalid sensor_type" in res_inv.get_json()["message"]

    # Query events
    res_list = api_client.get("/api/sensors/events?sensor_type=traffic_light")
    assert res_list.status_code == 200
    assert res_list.get_json()["count"] == 1


def test_evidence_metadata_lifecycle(api_client):
    """Test recording and querying evidence metadata records."""
    # Create a violation first
    v_res = api_client.post("/api/violations", json={"violation_type": "red_light"}).get_json()["data"]
    v_id = v_res["id"]

    # Record evidence
    ev_payload = {
        "violation_id": v_id,
        "file_path": "evidence/violations/red_light_frame_042.jpg",
        "media_type": "image",
        "metadata": {"frame_id": 42, "resolution": "1920x1080"},
    }
    res_create = api_client.post("/api/evidence", json=ev_payload)
    assert res_create.status_code == 201
    ev_data = res_create.get_json()["data"]
    assert ev_data["violation_id"] == v_id
    assert ev_data["file_path"] == "evidence/violations/red_light_frame_042.jpg"
    assert "captured_at" in ev_data
    ev_id = ev_data["id"]

    # Get evidence by ID
    res_get = api_client.get(f"/api/evidence/{ev_id}")
    assert res_get.status_code == 200
    assert res_get.get_json()["data"]["id"] == ev_id

    # 404 for missing evidence
    assert api_client.get("/api/evidence/99999").status_code == 404

    # Missing file_path -> 400
    assert api_client.post("/api/evidence", json={"violation_id": v_id}).status_code == 400

    # Non-existent violation_id -> 400
    assert api_client.post("/api/evidence", json={"violation_id": 99999, "file_path": "ev.jpg"}).status_code == 400

    # List evidence
    res_list = api_client.get(f"/api/evidence?violation_id={v_id}")
    assert res_list.status_code == 200
    assert res_list.get_json()["count"] == 1
