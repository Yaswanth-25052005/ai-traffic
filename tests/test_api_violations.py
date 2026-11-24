"""
API tests for violation creation, filtering, status review, and validation rules.
"""

def test_create_violation_success(api_client):
    """Test successful violation recording with validation."""
    payload = {
        "plate_number": "DL-01-AB-1234",
        "violation_type": "red_light",
        "confidence": 0.94,
        "evidence_path": "evidence/violations/test_red_light.jpg",
        "notes": "Crossed stop line at red light",
    }
    response = api_client.post("/api/violations", json=payload)
    assert response.status_code == 201
    data = response.get_json()["data"]
    assert data["violation_type"] == "red_light"
    assert data["confidence"] == 0.94
    assert data["review_status"] == "pending"
    assert "timestamp" in data


def test_create_violation_validation_rules(api_client):
    """Test violation type, confidence range, and status validation."""
    # Invalid violation type
    res_type = api_client.post("/api/violations", json={"violation_type": "illegal_drift"})
    assert res_type.status_code == 400
    assert "Invalid violation_type" in res_type.get_json()["message"]

    # Confidence below 0
    res_conf_low = api_client.post("/api/violations", json={"violation_type": "no_helmet", "confidence": -0.1})
    assert res_conf_low.status_code == 400

    # Confidence above 1
    res_conf_high = api_client.post("/api/violations", json={"violation_type": "no_helmet", "confidence": 1.5})
    assert res_conf_high.status_code == 400

    # Invalid review status
    res_status = api_client.post(
        "/api/violations",
        json={"violation_type": "overspeeding", "review_status": "forgiven"},
    )
    assert res_status.status_code == 400


def test_list_and_filter_violations(api_client):
    """Test violation listing and multi-criteria filters."""
    api_client.post("/api/violations", json={"plate_number": "KA-01-V1", "violation_type": "red_light"})
    api_client.post("/api/violations", json={"plate_number": "KA-01-V2", "violation_type": "no_helmet"})
    api_client.post("/api/violations", json={"plate_number": "MH-02-V3", "violation_type": "overspeeding"})

    # Filter by violation_type
    res_type = api_client.get("/api/violations?violation_type=red_light")
    assert res_type.status_code == 200
    assert res_type.get_json()["count"] == 1
    assert res_type.get_json()["data"][0]["violation_type"] == "red_light"

    # Filter by plate_number
    res_plate = api_client.get("/api/violations?plate_number=KA-01")
    assert res_plate.status_code == 200
    assert res_plate.get_json()["count"] == 2

    # Filter with invalid violation_type -> 400
    res_invalid = api_client.get("/api/violations?violation_type=bad_filter")
    assert res_invalid.status_code == 400


def test_get_violation_by_id_and_not_found(api_client):
    """Test retrieving violation by ID and 404 behavior for non-existent IDs."""
    create_res = api_client.post("/api/violations", json={"violation_type": "no_helmet"}).get_json()["data"]
    v_id = create_res["id"]

    res_found = api_client.get(f"/api/violations/{v_id}")
    assert res_found.status_code == 200
    assert res_found.get_json()["data"]["violation_type"] == "no_helmet"

    res_not_found = api_client.get("/api/violations/88888")
    assert res_not_found.status_code == 404
    assert res_not_found.get_json()["error"] == "ResourceNotFoundError"


def test_update_violation_status(api_client):
    """Test updating review status (pending -> approved -> rejected)."""
    create_res = api_client.post("/api/violations", json={"violation_type": "triple_riding"}).get_json()["data"]
    v_id = create_res["id"]
    assert create_res["review_status"] == "pending"

    # Approve
    res_app = api_client.patch(f"/api/violations/{v_id}/status", json={"review_status": "approved", "notes": "Verified by officer"})
    assert res_app.status_code == 200
    assert res_app.get_json()["data"]["review_status"] == "approved"
    assert res_app.get_json()["data"]["notes"] == "Verified by officer"

    # Reject
    res_rej = api_client.patch(f"/api/violations/{v_id}/status", json={"review_status": "rejected"})
    assert res_rej.status_code == 200
    assert res_rej.get_json()["data"]["review_status"] == "rejected"

    # Invalid status value
    res_inv = api_client.patch(f"/api/violations/{v_id}/status", json={"review_status": "dismissed"})
    assert res_inv.status_code == 400

    # 404 for non-existent violation
    res_404 = api_client.patch("/api/violations/77777/status", json={"review_status": "approved"})
    assert res_404.status_code == 404
