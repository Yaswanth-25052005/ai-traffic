"""
API tests for vehicle registration, update, deletion, search, and validation.
"""

def test_create_vehicle_success(api_client):
    """Test successful vehicle registration."""
    payload = {
        "plate_number": "MH-02-CD-5678",
        "vehicle_type": "car",
        "owner_name": "Karan Mehra",
        "vehicle_model": "Honda City",
        "color": "Silver",
    }
    response = api_client.post("/api/vehicles", json=payload)
    assert response.status_code == 201
    data = response.get_json()
    assert data["success"] is True
    assert data["data"]["plate_number"] == "MH-02-CD-5678"
    assert data["data"]["owner_name"] == "Karan Mehra"
    assert "id" in data["data"]


def test_create_vehicle_invalid_input(api_client):
    """Test rejection when plate_number is missing or empty."""
    # Missing plate_number
    res1 = api_client.post("/api/vehicles", json={"owner_name": "No Plate"})
    assert res1.status_code == 400
    assert res1.get_json()["status_code"] == 400

    # Empty plate_number
    res2 = api_client.post("/api/vehicles", json={"plate_number": "   "})
    assert res2.status_code == 400

    # Non-JSON payload
    res3 = api_client.post("/api/vehicles", data="plain text")
    assert res3.status_code == 400


def test_create_vehicle_duplicate_plate_rejection(api_client):
    """Test 409 Conflict when attempting to register duplicate plate."""
    payload = {"plate_number": "DL-04-XY-9999", "vehicle_type": "truck"}
    res1 = api_client.post("/api/vehicles", json=payload)
    assert res1.status_code == 201

    res2 = api_client.post("/api/vehicles", json=payload)
    assert res2.status_code == 409
    assert res2.get_json()["error"] == "DuplicateResourceError"


def test_list_and_search_vehicles(api_client):
    """Test vehicle listing and plate number search query."""
    api_client.post("/api/vehicles", json={"plate_number": "KA-01-AB-1000", "owner_name": "Alice"})
    api_client.post("/api/vehicles", json={"plate_number": "KA-02-CD-2000", "owner_name": "Bob"})
    api_client.post("/api/vehicles", json={"plate_number": "DL-01-EF-3000", "owner_name": "Charlie"})

    # List all
    res_all = api_client.get("/api/vehicles")
    assert res_all.status_code == 200
    assert res_all.get_json()["count"] == 3

    # Search for KA plates
    res_search = api_client.get("/api/vehicles?plate_number=KA")
    assert res_search.status_code == 200
    results = res_search.get_json()["data"]
    assert len(results) == 2
    assert all("KA" in v["plate_number"] for v in results)


def test_get_vehicle_by_id(api_client):
    """Test retrieving vehicle by ID and 404 behavior."""
    created = api_client.post("/api/vehicles", json={"plate_number": "UP-16-ZZ-4321"}).get_json()["data"]
    v_id = created["id"]

    res_found = api_client.get(f"/api/vehicles/{v_id}")
    assert res_found.status_code == 200
    assert res_found.get_json()["data"]["plate_number"] == "UP-16-ZZ-4321"

    res_not_found = api_client.get("/api/vehicles/999999")
    assert res_not_found.status_code == 404
    assert res_not_found.get_json()["error"] == "ResourceNotFoundError"


def test_update_vehicle(api_client):
    """Test updating existing vehicle details and duplicate conflict checks."""
    created = api_client.post("/api/vehicles", json={"plate_number": "HR-26-QQ-1111", "color": "Red"}).get_json()["data"]
    v_id = created["id"]

    # Valid update
    res_update = api_client.put(f"/api/vehicles/{v_id}", json={"color": "Blue", "owner_name": "Updated Owner"})
    assert res_update.status_code == 200
    assert res_update.get_json()["data"]["color"] == "Blue"
    assert res_update.get_json()["data"]["owner_name"] == "Updated Owner"

    # 404 on non-existent vehicle
    res_404 = api_client.put("/api/vehicles/88888", json={"color": "Green"})
    assert res_404.status_code == 404

    # 409 conflict when updating to an existing plate
    api_client.post("/api/vehicles", json={"plate_number": "HR-26-QQ-2222"})
    res_conflict = api_client.put(f"/api/vehicles/{v_id}", json={"plate_number": "HR-26-QQ-2222"})
    assert res_conflict.status_code == 409


def test_delete_vehicle_lifecycle_and_safety(api_client):
    """Test vehicle deletion and safety protection against deleting vehicles with violation history."""
    v_res = api_client.post("/api/vehicles", json={"plate_number": "AP-09-MM-7777"})
    v_id = v_res.get_json()["data"]["id"]

    # Delete vehicle with no violations -> success
    del_res = api_client.delete(f"/api/vehicles/{v_id}")
    assert del_res.status_code == 200

    # Ensure it no longer exists
    assert api_client.get(f"/api/vehicles/{v_id}").status_code == 404

    # Re-create and attach a violation
    v2_res = api_client.post("/api/vehicles", json={"plate_number": "AP-09-MM-8888"})
    v2_id = v2_res.get_json()["data"]["id"]
    api_client.post("/api/violations", json={"vehicle_id": v2_id, "violation_type": "red_light"})

    # Attempt delete -> 409 conflict
    del_blocked = api_client.delete(f"/api/vehicles/{v2_id}")
    assert del_blocked.status_code == 409
    assert "Cannot delete vehicle" in del_blocked.get_json()["message"]
