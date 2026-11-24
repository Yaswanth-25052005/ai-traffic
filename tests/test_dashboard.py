"""
Tests for Admin Dashboard pages, statistics aggregation API, and safe evidence serving.
"""

from pathlib import Path


def test_dashboard_stats_api(api_client):
    """Verify that /api/dashboard/stats returns HTTP 200 and complete metrics structure."""
    response = api_client.get("/api/dashboard/stats")
    assert response.status_code == 200
    assert response.is_json

    json_data = response.get_json()
    assert json_data["success"] is True
    stats = json_data["data"]

    # Verify all expected metric fields are present
    assert "vehicles_count" in stats
    assert "violations_total" in stats
    assert "violations_pending" in stats
    assert "violations_approved" in stats
    assert "violations_rejected" in stats
    assert "sensor_events_total" in stats
    assert "evidence_total" in stats
    assert "violations_by_type" in stats
    assert "violations_by_status" in stats
    assert "recent_activity" in stats

    # Check structure of breakdowns
    for vtype in ["red_light", "no_helmet", "triple_riding", "overspeeding"]:
        assert vtype in stats["violations_by_type"]


def test_dashboard_home_route_html(api_client):
    """Verify dashboard home view returns HTTP 200 and renders HTML when requested by browser."""
    # Browser request with Accept: text/html
    res_browser = api_client.get("/", headers={"Accept": "text/html,application/xhtml+xml"})
    assert res_browser.status_code == 200
    assert "text/html" in res_browser.content_type
    html = res_browser.get_data(as_text=True)
    assert "Live Traffic Monitoring Center" in html
    assert "stat-total-vehicles" in html
    assert "chart-violations-type" in html

    # Explicit /dashboard route
    res_dash = api_client.get("/dashboard")
    assert res_dash.status_code == 200
    assert "text/html" in res_dash.content_type


def test_monitoring_page_render(api_client):
    """Verify live monitoring page returns HTTP 200 and renders camera standby and sensor containers."""
    response = api_client.get("/monitoring")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)

    # Required camera placeholder & connection status
    assert "Camera integration will be available in Phase 4." in html
    assert "Not connected – hardware integration pending" in html

    # Traffic signal, sensor status, vehicle count, and event table markers
    assert "signal-state-text" in html
    assert "live-vehicle-detection-count" in html
    assert ">0<" in html
    assert "monitoring-sensors-table-body" in html
    assert "sensor-health-list" in html


def test_vehicle_management_page_render(api_client):
    """Verify vehicle registry UI page returns HTTP 200 and renders expected DOM containers."""
    response = api_client.get("/vehicles")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)
    assert "Registered Vehicles" in html
    assert "vehicles-table-body" in html
    assert "modal-vehicle" in html


def test_violation_management_page_render(api_client):
    """Verify violation tracking UI page returns HTTP 200 and renders filter controls."""
    response = api_client.get("/violations")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)
    assert "Traffic Infraction Log" in html
    assert "filter-type" in html
    assert "violations-table-body" in html
    assert "modal-violation-detail" in html


def test_evidence_page_render(api_client):
    """Verify evidence management UI page returns HTTP 200 and renders table."""
    response = api_client.get("/evidence")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)
    assert "Evidence &amp; Visual Snapshots" in html or "Evidence & Visual Snapshots" in html
    assert "evidence-table-body" in html
    assert "modal-evidence-preview" in html


def test_sensor_events_page_render(api_client):
    """Verify sensor events telemetry UI page returns HTTP 200 and renders table."""
    response = api_client.get("/sensors")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)
    assert "IoT Sensor Events &amp; Telemetry" in html or "IoT Sensor Events & Telemetry" in html
    assert "sensors-table-body" in html
    assert "filter-sensor-type" in html


def test_system_status_page_render(api_client):
    """Verify system diagnostics UI page returns HTTP 200 and renders diagnostic cards."""
    response = api_client.get("/system")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)
    assert "Edge Node Diagnostics" in html
    assert "sys-app-badge" in html
    assert "sys-db-badge" in html


def test_safe_evidence_serving(api_client, isolated_app):
    """Verify safe evidence file serving, 404 on missing file, and prevention of path traversal."""
    evidence_dir = Path(isolated_app.config["EVIDENCE_DIR"])
    evidence_dir.mkdir(parents=True, exist_ok=True)

    # 1. Existing valid file
    test_img = evidence_dir / "sample_violation.jpg"
    test_img.write_bytes(b"\xFF\xD8\xFF\xE0MockJpegBytes")

    res_found = api_client.get("/evidence/file/sample_violation.jpg")
    assert res_found.status_code == 200
    assert res_found.data == b"\xFF\xD8\xFF\xE0MockJpegBytes"

    # 2. Missing file -> 404
    res_missing = api_client.get("/evidence/file/non_existent.jpg")
    assert res_missing.status_code == 404

    # 3. Path traversal attack attempt -> blocked (403 or 404)
    res_traversal = api_client.get("/evidence/file/../../app.py")
    assert res_traversal.status_code in (403, 404)
