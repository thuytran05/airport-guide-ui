import json
import time
import threading
import collections
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ros_config import RosConfig
from app.adapters.factory import get_robot_adapter
from app.adapters.ros_adapter import RosRobotAdapter
from app.auth.security import create_access_token
from app.auth.models import UserRole


class DummyStringMsg:
    def __init__(self, data: str):
        self.data = data


class DummyPublisher:
    def __init__(self):
        self.published = []

    def publish(self, msg):
        self.published.append(json.loads(msg.data))


def _create_isolated_escort_adapter() -> RosRobotAdapter:
    ad = object.__new__(RosRobotAdapter)
    ad._lock = threading.RLock()
    ad._io_lock = threading.Lock()
    ad._cfg = RosConfig()
    ad._escort_mode = True
    ad._control_mode = "AUTO"
    ad._navigation_state = "IDLE"
    ad._has_goal = False
    ad._goal_id = ""
    ad._trip_id = ""
    ad._destination_id = ""
    ad._voice_state = "IDLE"
    ad._voice_transcript = None
    ad._voice_response = None
    ad._voice_start_in_progress = False
    ad._voice_proposal = None
    ad._voice_requester_id = ""
    ad._voice_session_id = ""
    ad._message = "Đang kết nối tới ws..."
    ad._destinations = []
    ad._destinations_version = 0
    ad._pending_dest_modifications = set()
    ad._occupancy_grid_data = None
    ad._alerts = []
    ad._path = None
    ad._path_version = 0
    ad._current_goal_handle = None
    ad._current_target_pose = None
    ad._current_goal_dispatch_time = 0.0
    ad._active_request_id = ""
    ad._cancel_requested_for = None
    ad._pause_requested_for = None
    ad._owner_id = ""
    ad._distance_remaining = None
    ad._estimated_time_remaining = None
    ad._number_of_recoveries = 0
    ad._nav2_has_active_goal = False
    ad._nav2_action_status_received = False
    ad._pose = {"x": 0.0, "y": 0.0, "theta": 0.0}
    ad._pose_frame_id = "map"
    ad._pose_stamp = {"sec": 1, "nanosec": 0}
    ad._battery_percent = None
    ad._is_connected = False
    ad._last_pose_time = time.time()
    ad._last_clock_sec = 10.0
    ad._last_clock_monotonic = time.monotonic()
    ad._clock_stalled = False
    ad._sim_restarted = False
    ad._pose_epoch = 0
    ad._pose_received_epoch = 0
    ad._map_version = "map-v1"
    ad._map_png = b"png"
    ad._map_meta = None
    ad._disposed = False
    ad._action_nav = None
    ad._pub_cmd_vel = None
    ad._cli_voice_start = None
    ad._cli_set_manual = None
    ad._cli_upsert_dest = None
    ad._manual_operator_id = None
    ad._active_hold_id = None
    ad._released_hold_ids = collections.OrderedDict()
    ad._last_manual_seq = 0
    ad._current_manual_twist = (0.0, 0.0)
    ad._last_manual_cmd_time = 0.0

    ad._init_escort_state_locked()
    ad._pub_escort_ui_request = DummyPublisher()
    return ad


def test_escort_ros_config_profile(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    cfg = RosConfig()
    assert cfg.active_profile == "escort"
    assert cfg.escort_mode is True
    assert cfg.ros_domain_id == 44
    assert cfg.use_sim_time is True
    assert cfg.get_action("navigate").enabled is False
    assert cfg.get_topic("cmd_vel_manual").enabled is False
    assert cfg.get_topic("escort_places_catalog").name == "/voice/places_catalog"
    assert cfg.get_topic("escort_ui_request").name == "/voice/ui_request"


def test_escort_adapter_blocks_direct_control_and_routes_requests(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()

    # 1. Không khởi tạo Nav2 ActionClient hay cmd_vel publisher hay đọc YAML
    assert ad._action_nav is None
    assert ad._pub_cmd_vel is None
    assert ad.get_destinations() == []
    assert ad.is_manual_consumer_available() is False
    assert ad.is_voice_available() is False

    # 2. Chặn tất cả các đường điều khiển độc lập kể cả với Admin
    assert ad.set_manual_control(True, operator_id="admin")["success"] is False
    assert ad.send_manual_velocity(0.2, 0.0, operator_id="admin")["success"] is False
    assert ad.pause_navigation()["success"] is False
    assert ad.resume_navigation()["success"] is False
    assert ad.upsert_destination({"id": "x", "name": "X", "pose": {}})["success"] is False
    assert ad.delete_destination("x")["success"] is False
    assert ad.start_voice_session("passenger")["success"] is False

    # 3. Nhận catalog & ui_status & tracking từ ws
    catalog_payload = {
        "schema_version": "1.0",
        "read_only": True,
        "source_file": "places_sim.json",
        "default_frame_id": "map",
        "places": [
            {
                "id": "gate_15",
                "name": "Cổng số 15",
                "category": "gate",
                "enabled": True,
                "frame_id": "map",
                "x": 2.0,
                "y": -0.5,
                "yaw": 0.0,
                "aliases": ["cổng 15"],
            }
        ],
        "categories": [
            {"id": "toilet", "name": "Nhà vệ sinh", "enabled": True, "members": ["toilet_1"]}
        ],
    }
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps(catalog_payload)))
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "IDLE",
        "enable_escort": True,
        "supported_actions": ["navigate_id", "text_nlu", "cancel", "replace_id"],
        "active_mission": None,
        "last_terminal_mission": None,
        "recent_requests": [],
    })))
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "IDLE",
        "locked": False,
        "obs_fresh": True,
        "session_id": None,
        "reason_code": "NO_HAND_RAISE",
    })))

    dests = ad.get_destinations()
    assert len(dests) == 1
    assert dests[0]["id"] == "gate_15"
    assert dests[0]["name"] == "Cổng số 15"

    # 4. Từ chối trước khóa: gửi navigate_id sang ws, ws phát feedback REJECTED
    res_req = ad.start_navigation("gate_15", owner_id="pax_1", client_request_id="req-before-lock")
    assert res_req["success"] is True
    assert res_req["client_request_id"] == "req-before-lock"
    # HTTP thành công KHÔNG tự chuyển sang NAVIGATING!
    assert ad.get_status()["navigation_state"] == "IDLE"
    assert ad._pub_escort_ui_request.published[-1] == {
        "client_request_id": "req-before-lock",
        "type": "navigate_id",
        "destination_id": "gate_15",
    }

    ad._on_escort_voice_feedback(DummyStringMsg(json.dumps({
        "event": "REJECTED",
        "status": "ESCORT_NOT_LOCKED",
        "client_request_id": "req-before-lock",
        "speech_text": "Vui lòng giơ tay trước camera.",
    })))
    st = ad.get_status()
    assert st["escort"]["last_feedback"]["event"] == "REJECTED"
    assert st["escort"]["last_feedback"]["status"] == "ESCORT_NOT_LOCKED"

    # 5. Double-click / retry gửi cùng client_request_id giữ nguyên ID
    ad.start_navigation("gate_15", owner_id="pax_1", client_request_id="req-dup-1")
    ad.start_navigation("gate_15", owner_id="pax_1", client_request_id="req-dup-1")
    assert ad._pub_escort_ui_request.published[-1]["client_request_id"] == "req-dup-1"
    assert ad._pub_escort_ui_request.published[-2]["client_request_id"] == "req-dup-1"

    # 6. Gửi câu tiếng Việt nguyên văn tới NLU ws (không chạy voice_matcher)
    res_nlu = ad.send_voice_text_nlu("Dẫn tôi tới cổng 15", owner_id="pax_1", client_request_id="req-nlu-1")
    assert res_nlu["success"] is True
    assert ad._pub_escort_ui_request.published[-1] == {
        "client_request_id": "req-nlu-1",
        "type": "text_nlu",
        "text": "Dẫn tôi tới cổng 15",
    }


def test_escort_two_users_late_terminal_stale_tracking_and_disconnect(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "places": [{"id": "gate_15", "name": "Cổng 15", "x": 1.0, "y": 2.0, "yaw": 0.0, "enabled": True}],
        "categories": [],
    })))
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "IDLE",
        "supported_actions": ["navigate_id", "text_nlu", "cancel", "replace_id"],
        "active_mission": None,
    })))

    # User A bắt đầu chuyến
    res_a = ad.start_navigation("gate_15", owner_id="pax_A", client_request_id="req-A-1")
    assert res_a["success"] is True

    # ws xác nhận active_mission cho req-A-1
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {
            "mission_id": "mis_2",
            "client_request_id": "req-A-1",
            "destination_id": "gate_15",
            "destination_name": "Cổng 15",
            "session_id": "sess-tracking-99",
            "goal_attempt_id": "goal_2",
            "nav2_uuid": "uuid-2",
            "status": "NAVIGATING",
        },
        "last_terminal_mission": None,
    })))
    assert ad.get_status()["navigation_state"] == "NAVIGATING"
    # Phân biệt session_id của Tracking với owner_id của web
    assert ad.get_owner_id() == "pax_A"
    assert ad.get_status()["escort"]["active_mission"]["session_id"] == "sess-tracking-99"

    # Hai user khác nhau: User B không thể hủy hay gửi đè chuyến của User A
    res_b_nav = ad.start_navigation("gate_15", owner_id="pax_B")
    assert res_b_nav["success"] is False
    res_b_cancel = ad.cancel_navigation(owner_id="pax_B", is_admin=False)
    assert res_b_cancel["success"] is False

    # Terminal cũ đến muộn (mis_1) KHÔNG được ghi đè chuyến mới (mis_2)
    ad._on_escort_voice_feedback(DummyStringMsg(json.dumps({
        "event": "SUCCEEDED",
        "status": "SUCCEEDED",
        "mission_id": "mis_1",
        "client_request_id": "req-old",
    })))
    assert ad.get_status()["navigation_state"] == "NAVIGATING"
    assert ad.get_status()["escort"]["active_mission"]["mission_id"] == "mis_2"

    # Dữ liệu Tracking hết hạn -> stale = True, obs_fresh = False, locked = False
    ad._escort_last_tracking_mono = time.monotonic() - 5.0
    st_stale = ad.get_status()
    assert st_stale["escort"]["tracking"]["stale"] is True
    assert st_stale["escort"]["tracking"]["obs_fresh"] is False
    assert st_stale["escort"]["tracking"]["locked"] is False

    # Mất nguồn ws (ui_status & nav_state quá hạn) -> ws_connected = False, catalog_stale = True, giữ catalog cũ & chặn khởi hành
    ad._escort_last_ui_status_mono = time.monotonic() - 10.0
    ad._escort_last_nav_state_mono = time.monotonic() - 10.0
    st_disc = ad.get_status()
    assert st_disc["is_connected"] is False
    assert st_disc["escort"]["ws_connected"] is False
    assert st_disc["escort"]["catalog_stale"] is True
    assert len(ad.get_destinations()) == 1
    res_blocked = ad.start_navigation("gate_15", owner_id="pax_A")
    assert res_blocked["success"] is False

    # Reconnect: nhận lại catalog & ui_status từ ws
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "places": [
            {"id": "gate_15", "name": "Cổng 15", "x": 1.0, "y": 2.0, "yaw": 0.0, "enabled": True},
            {"id": "gate_16", "name": "Cổng 16", "x": 3.0, "y": 4.0, "yaw": 0.0, "enabled": True},
        ],
        "categories": [],
    })))
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "IDLE",
        "active_mission": None,
        "last_terminal_mission": {
            "mission_id": "mis_2",
            "destination_id": "gate_15",
            "destination_name": "Cổng 15",
            "status": "CANCELED",
            "reason": "ESCORT_SAFETY_ABORT",
        },
    })))
    st_reconn = ad.get_status()
    assert st_reconn["is_connected"] is True
    assert st_reconn["escort"]["ws_connected"] is True
    assert st_reconn["escort"]["catalog_stale"] is False
    assert st_reconn["navigation_state"] == "CANCELED"
    assert len(ad.get_destinations()) == 2


def test_escort_fastapi_endpoints_permissions_and_blocks(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "places": [{"id": "gate_15", "name": "Cổng 15", "x": 1.0, "y": 2.0, "yaw": 0.0, "enabled": True}],
        "categories": [],
    })))
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "IDLE",
        "supported_actions": ["navigate_id", "text_nlu", "cancel", "replace_id"],
        "active_mission": None,
    })))

    app.dependency_overrides[get_robot_adapter] = lambda: ad
    try:
        client = TestClient(app)
        login_res = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        assert login_res.status_code == 200
        admin_token = login_res.json()["access_token"]

        sess_res = client.post("/api/auth/session")
        assert sess_res.status_code == 200
        pax_token = sess_res.json()["session_token"]
        admin_hdr = {"Authorization": f"Bearer {admin_token}"}
        pax_hdr = {"Authorization": f"Bearer {pax_token}"}

        # Admin bị chặn các đường điều khiển độc lập ở API
        assert client.post("/api/robot/control/manual", json={"enable": True}, headers=admin_hdr).status_code == 403
        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.1, "angular_z": 0.0}, headers=admin_hdr).status_code == 403
        assert client.post("/api/robot/destinations", json={"id": "x", "name": "X", "pose": {}}, headers=admin_hdr).status_code == 403
        assert client.delete("/api/robot/destinations/gate_15", headers=admin_hdr).status_code == 403
        assert client.post("/api/robot/pause", headers=admin_hdr).status_code == 400
        assert client.post("/api/robot/resume", headers=admin_hdr).status_code == 400

        # Hành khách gửi text_nlu và navigate_id
        r_nlu = client.post("/api/robot/voice/text", json={"text": "Đưa tôi ra cổng 15"}, headers=pax_hdr)
        assert r_nlu.status_code == 200
        assert r_nlu.json()["accepted"] is True

        r_nav = client.post("/api/robot/navigate", json={"destination_id": "gate_15"}, headers=pax_hdr)
        assert r_nav.status_code == 200
        assert r_nav.json()["accepted"] is True
    finally:
        app.dependency_overrides.pop(get_robot_adapter, None)


def test_escort_restart_ownership_and_nlu_permissions(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._escort_owners_file = tmp_path / "escort_owners.json"
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "places": [{"id": "gate_15", "name": "Cổng 15", "x": 1.0, "y": 2.0, "yaw": 0.0, "enabled": True}],
        "categories": [],
    })))

    # 1. Gateway vừa khởi động, chưa nhận /voice/ui_status -> báo đang đồng bộ, không publish ROS
    res_sync = ad.cancel_navigation(owner_id="pax_A", is_admin=False)
    assert res_sync["success"] is False
    assert "đang đồng bộ" in res_sync["message"].lower()
    assert len(ad._pub_escort_ui_request.published) == 0

    # Nhận /voice/ui_status có chuyến đang chạy nhưng CHƯA XÁC MINH ĐƯỢC CHỦ (mất mapping)
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {
            "mission_id": "mis_unknown_owner",
            "client_request_id": "req-lost-1",
            "destination_id": "gate_15",
            "destination_name": "Cổng 15",
            "status": "NAVIGATING",
        },
    })))

    # Passenger (kể cả ID bắt đầu bằng "admin_fake" nhưng is_admin=False) bị từ chối & không publish ROS
    res_fake_admin = ad.cancel_navigation(owner_id="admin_fake", is_admin=False)
    assert res_fake_admin["success"] is False
    assert "Chưa xác minh được chủ chuyến" in res_fake_admin["message"]
    res_nlu_unknown = ad.send_voice_text_nlu("hủy chuyến đi", owner_id="pax_B", is_admin=False)
    assert res_nlu_unknown["success"] is False
    assert len(ad._pub_escort_ui_request.published) == 0

    # Admin thật (is_admin=True từ role server) vẫn hủy được
    res_adm = ad.cancel_navigation(owner_id="admin", is_admin=True)
    assert res_adm["success"] is True
    assert len(ad._pub_escort_ui_request.published) == 1

    # 2. Chống ghi đè chủ chuyến khi trùng client_request_id giữa 2 tài khoản
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({"mission_state": "IDLE", "active_mission": None})))
    ad._pub_escort_ui_request.published.clear()
    assert ad.start_navigation("gate_15", owner_id="pax_A", client_request_id="shared-cid")["success"] is True
    # Tài khoản khác gửi cùng client_request_id không được ghi đè pax_A
    ad._publish_escort_ui_request_locked({"client_request_id": "shared-cid", "type": "navigate_id"}, owner_id="pax_B")
    assert ad._escort_req_owners["shared-cid"] == "pax_A"

    # 3. Lưu và khôi phục chủ chuyến qua file escort_owners.json sau restart
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {
            "mission_id": "mis_A_1",
            "client_request_id": "shared-cid",
            "destination_id": "gate_15",
            "destination_name": "Cổng 15",
            "status": "NAVIGATING",
        },
    })))
    assert ad.get_owner_id() == "pax_A"

    # Mô phỏng restart: tạo adapter mới nạp từ cùng file escort_owners.json
    ad2 = _create_isolated_escort_adapter()
    ad2._escort_owners_file = tmp_path / "escort_owners.json"
    ad2._load_escort_owners_locked()
    ad2._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {
            "mission_id": "mis_A_1",
            "client_request_id": "shared-cid",
            "destination_id": "gate_15",
            "destination_name": "Cổng 15",
            "status": "NAVIGATING",
        },
    })))
    assert ad2.get_owner_id() == "pax_A"

    # Passenger B bị chặn cả nút hủy lẫn text_nlu "hủy chuyến đi", 0 ROS message được publish
    assert ad2.cancel_navigation(owner_id="pax_B", is_admin=False)["success"] is False
    assert ad2.send_voice_text_nlu("hủy chuyến đi", owner_id="pax_B", is_admin=False)["success"] is False
    assert len(ad2._pub_escort_ui_request.published) == 0

    # Chủ chuyến A và Admin hợp lệ được phép gửi lệnh
    assert ad2.send_voice_text_nlu("hủy chuyến đi", owner_id="pax_A", is_admin=False)["success"] is True
    assert ad2.cancel_navigation(owner_id="admin", is_admin=True)["success"] is True
    assert len(ad2._pub_escort_ui_request.published) == 2


def test_escort_disconnect_clears_live_map_pose_and_navigating():
    from app.adapters.ros_adapter import MapMetadata

    ad = _create_isolated_escort_adapter()
    assert ad._cfg.use_sim_time is True
    ad._clock_stalled = False
    ad._sim_restarted = False
    ad._pose = {"x": 1.2, "y": -0.5, "theta": 0.3}
    ad._pose_epoch = 0
    ad._pose_received_epoch = 0
    ad._map_meta = MapMetadata(resolution=0.05, width=100, height=100, origin_x=-2.5, origin_y=-2.5, origin_yaw=0.0)
    ad._map_frame_id = "map"
    ad._map_stamp = {"sec": 1, "nanosec": 0}
    ad._map_version = "123-abc"
    ad._map_png = b"fake-png"
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {
            "mission_id": "mis_live",
            "client_request_id": "req-live",
            "destination_id": "checkin",
            "destination_name": "quầy làm thủ tục",
            "status": "NAVIGATING",
        },
    })))

    st_live = ad.get_status()
    assert st_live["is_connected"] is True
    assert st_live["map_version"] == "123-abc"
    assert st_live["pose"] == {"x": 1.2, "y": -0.5, "theta": 0.3}
    assert st_live["navigation_state"] == "NAVIGATING"
    assert ad.get_map_metadata() is not None

    # Khi mất kết nối ws + sim clock stalled -> không trả map, pose, hoặc NAVIGATING cũ như dữ liệu live
    ad._escort_last_ui_status_mono = time.monotonic() - 10.0
    ad._escort_last_nav_state_mono = time.monotonic() - 10.0
    ad._clock_stalled = True
    st_down = ad.get_status()
    assert st_down["is_connected"] is False
    assert st_down["is_data_stale"] is True
    assert st_down["map_version"] is None
    assert st_down["pose"] is None
    assert st_down["navigation_state"] == "IDLE"
    assert st_down["escort"]["mission_state"] == "IDLE"
    assert st_down["escort"]["active_mission"] is None
    assert ad.get_map_metadata() is None


def test_escort_places_admin_crud_contract_and_guards(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.adapters.factory import get_robot_adapter

    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._pub_escort_places_admin_request = DummyPublisher()

    # Giả lập ws trả kết quả đồng bộ ngay khi gateway publish lên /voice/places_admin_request
    orig_publish = ad._pub_escort_places_admin_request.publish

    def auto_reply_publish(msg):
        orig_publish(msg)
        req = json.loads(msg.data)
        cid = req["client_request_id"]
        op = req["operation"]
        rev = int(req.get("expected_revision") or 1) + 1
        ad._on_escort_places_admin_result(DummyStringMsg(json.dumps({
            "schema_version": "1.0",
            "client_request_id": cid,
            "ok": True,
            "status": "OK",
            "message": f"Đã {op} điểm {req['destination_id']} (revision={rev}).",
            "operation": op,
            "destination_id": req["destination_id"],
            "map_id": req["map_id"],
            "revision": rev,
        })))

    ad._pub_escort_places_admin_request.publish = auto_reply_publish

    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "map_id": "turtlebot3_world",
        "revision": 1,
        "read_only": False,
        "admin_write_enabled": True,
        "places": [
            {"id": "checkin", "name": "quầy làm thủ tục", "x": -1.0, "y": -1.8, "yaw": -1.57, "enabled": True},
        ],
        "categories": [],
    })))
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({"mission_state": "IDLE"})))

    app.dependency_overrides[get_robot_adapter] = lambda: ad
    try:
        client = TestClient(app)
        admin_token = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"}).json()["access_token"]
        pax_token = client.post("/api/auth/session").json()["session_token"]
        admin_hdr = {"Authorization": f"Bearer {admin_token}"}
        pax_hdr = {"Authorization": f"Bearer {pax_token}"}

        pose_payload = {
            "position": {"x": 1.2, "y": 0.4, "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
        }

        # 1. Passenger bị chặn 403 trên tất cả endpoint ghi
        assert client.post(
            "/api/robot/destinations",
            json={"id": "tmp_gate", "name": "Cổng tạm", "map_id": "turtlebot3_world", "pose": pose_payload},
            headers=pax_hdr,
        ).status_code == 403
        assert client.patch(
            "/api/robot/destinations/checkin/enabled",
            json={"enabled": False, "expected_revision": 1, "map_id": "turtlebot3_world"},
            headers=pax_hdr,
        ).status_code == 403
        assert client.delete("/api/robot/destinations/checkin?expected_revision=1", headers=pax_hdr).status_code == 403
        assert len(ad._pub_escort_places_admin_request.published) == 0

        # 2. Admin tạo mới (create)
        r_create = client.post(
            "/api/robot/destinations",
            json={
                "id": "tmp_gate",
                "name": "Cổng tạm",
                "map_id": "turtlebot3_world",
                "expected_revision": 1,
                "operation": "create",
                "pose": pose_payload,
            },
            headers=admin_hdr,
        )
        assert r_create.status_code == 200
        assert r_create.json()["success"] is True
        sent_create = ad._pub_escort_places_admin_request.published[-1]
        assert sent_create["gateway_asserted_admin"] is True
        assert sent_create["operation"] == "create"
        assert sent_create["map_id"] == "turtlebot3_world"
        assert sent_create["expected_revision"] == 1
        assert sent_create["destination_id"] == "tmp_gate"

        # 3. Admin cập nhật (update) giữ nguyên destination_id
        r_upd = client.post(
            "/api/robot/destinations",
            json={
                "id": "checkin",
                "name": "Quầy thủ tục mới",
                "map_id": "turtlebot3_world",
                "expected_revision": 1,
                "operation": "update",
                "pose": pose_payload,
            },
            headers=admin_hdr,
        )
        assert r_upd.status_code == 200
        sent_upd = ad._pub_escort_places_admin_request.published[-1]
        assert sent_upd["operation"] == "update"
        assert sent_upd["destination_id"] == "checkin"

        # 4. Admin vô hiệu hóa (set_enabled) & xóa (delete)
        r_dis = client.patch(
            "/api/robot/destinations/checkin/enabled",
            json={"enabled": False, "expected_revision": 1, "map_id": "turtlebot3_world"},
            headers=admin_hdr,
        )
        assert r_dis.status_code == 200
        assert ad._pub_escort_places_admin_request.published[-1]["operation"] == "set_enabled"

        r_del = client.delete(
            "/api/robot/destinations/checkin?expected_revision=1&map_id=turtlebot3_world",
            headers=admin_hdr,
        )
        assert r_del.status_code == 200
        assert ad._pub_escort_places_admin_request.published[-1]["operation"] == "delete"

        # 5. Sai revision hoặc sai map_id -> 409 Conflict và không publish
        prev_count = len(ad._pub_escort_places_admin_request.published)
        r_rev_conflict = client.post(
            "/api/robot/destinations",
            json={
                "id": "tmp_gate",
                "name": "Cổng tạm",
                "map_id": "turtlebot3_world",
                "expected_revision": 99,
                "pose": pose_payload,
            },
            headers=admin_hdr,
        )
        assert r_rev_conflict.status_code == 409

        r_map_mismatch = client.post(
            "/api/robot/destinations",
            json={
                "id": "tmp_gate",
                "name": "Cổng tạm",
                "map_id": "wrong_map",
                "expected_revision": 1,
                "pose": pose_payload,
            },
            headers=admin_hdr,
        )
        assert r_map_mismatch.status_code == 409
        assert len(ad._pub_escort_places_admin_request.published) == prev_count

        # 6. Mất kết nối ws -> 503 và không publish
        ad._escort_last_ui_status_mono = time.monotonic() - 10.0
        ad._escort_last_nav_state_mono = time.monotonic() - 10.0
        r_offline = client.post(
            "/api/robot/destinations",
            json={
                "id": "tmp_gate",
                "name": "Cổng tạm",
                "map_id": "turtlebot3_world",
                "expected_revision": 1,
                "pose": pose_payload,
            },
            headers=admin_hdr,
        )
        assert r_offline.status_code == 503
        assert len(ad._pub_escort_places_admin_request.published) == prev_count
    finally:
        app.dependency_overrides.pop(get_robot_adapter, None)


def test_escort_manual_dpad_contract_and_lock_reasons(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.adapters.factory import get_robot_adapter

    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._pub_escort_manual_drive = DummyPublisher()

    directions = {
        "forward": {"linear_x": 0.25, "angular_z": 0.0, "label": "Tiến"},
        "rotate_left": {"linear_x": 0.0, "angular_z": 0.20, "label": "Quay trái (CCW)"},
        "rotate_right": {"linear_x": 0.0, "angular_z": -0.20, "label": "Quay phải (CW)"},
        "stop": {"linear_x": 0.0, "angular_z": 0.0, "label": "Dừng"},
    }

    orig_publish = ad._pub_escort_manual_drive.publish

    def auto_reply_manual(msg):
        orig_publish(msg)
        req = json.loads(msg.data)
        ad._on_escort_manual_drive_result(DummyStringMsg(json.dumps({
            "schema_version": "1.0",
            "client_request_id": req["client_request_id"],
            "ok": True,
            "status": "DRIVING" if req["action"] != "release" else "RELEASED",
            "message": f"{req['action']}: {req['direction']}",
            "admin_id": req["admin_id"],
            "press_id": req["press_id"],
            "action": req["action"],
        })))

    ad._pub_escort_manual_drive.publish = auto_reply_manual

    app.dependency_overrides[get_robot_adapter] = lambda: ad
    try:
        client = TestClient(app)
        admin1_token = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"}).json()["access_token"]
        admin2_token = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"}).json()["access_token"]
        pax_token = client.post("/api/auth/session").json()["session_token"]

        adm1_hdr = {"Authorization": f"Bearer {admin1_token}"}
        adm2_hdr = {"Authorization": f"Bearer {admin2_token}"}
        pax_hdr = {"Authorization": f"Bearer {pax_token}"}

        # 1. Offline -> Robot chưa kết nối, POST /control/velocity -> 503
        st_off = client.get("/api/robot/status", headers=adm1_hdr).json()
        assert st_off["can_manual_control"] is False
        assert st_off["manual_lock_reason"] == "Robot chưa kết nối"
        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "action": "press", "direction": "forward"}, headers=adm1_hdr).status_code == 503

        # 2. ws online nhưng chưa công bố manual_drive.supported -> khóa & 403
        ad._on_escort_ui_status(DummyStringMsg(json.dumps({
            "mission_state": "IDLE",
            "supported_actions": ["navigate_id", "text_nlu", "cancel", "replace_id"],
        })))
        st_unsup = client.get("/api/robot/status", headers=adm1_hdr).json()
        assert st_unsup["can_manual_control"] is False
        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "action": "press", "direction": "forward"}, headers=adm1_hdr).status_code == 403

        # 3. ws công bố manual_drive.available=True -> Admin sẵn sàng lái, Passenger bị chặn 403
        ad._on_escort_ui_status(DummyStringMsg(json.dumps({
            "mission_state": "IDLE",
            "manual_drive": {
                "supported": True,
                "available": True,
                "lock_reason": "OK",
                "active": False,
                "active_admin_id": None,
                "active_press_id": None,
                "directions": directions,
            },
        })))
        st_ready = client.get("/api/robot/status", headers=adm1_hdr).json()
        assert st_ready["can_manual_control"] is True
        assert st_ready["manual_lock_reason"] is None

        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "action": "press", "direction": "forward"}, headers=pax_hdr).status_code == 403

        # Hướng backward chưa được hỗ trợ -> 400 UNSUPPORTED_DIRECTION
        assert client.post("/api/robot/control/velocity", json={"linear_x": -0.2, "angular_z": 0.0, "seq": 1, "hold_id": "p-back", "action": "press", "direction": "backward"}, headers=adm1_hdr).status_code == 400

        # Admin 1 press -> hold (khi odom != 0, active=True) -> release
        r_press = client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "seq": 1, "hold_id": "p-1", "action": "press", "direction": "forward"}, headers=adm1_hdr)
        assert r_press.status_code == 200
        assert ad._pub_cmd_vel is None
        sent_press = ad._pub_escort_manual_drive.published[-1]
        assert sent_press["gateway_asserted_admin"] is True
        assert sent_press["action"] == "press"
        assert sent_press["direction"] == "forward"
        assert sent_press["press_id"] == "p-1"
        assert sent_press["seq"] == 1
        admin1_id = sent_press["admin_id"]

        # ws phản ánh Admin 1 đang active (odom != 0 nhưng available=True với Admin 1)
        ad._on_escort_ui_status(DummyStringMsg(json.dumps({
            "mission_state": "IDLE",
            "manual_drive": {
                "supported": True,
                "available": True,
                "lock_reason": "OK",
                "active": True,
                "active_admin_id": admin1_id,
                "active_press_id": "p-1",
                "directions": directions,
            },
        })))
        assert client.get("/api/robot/status", headers=adm1_hdr).json()["can_manual_control"] is True
        r_hold = client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "seq": 2, "hold_id": "p-1", "action": "hold", "direction": "forward"}, headers=adm1_hdr)
        assert r_hold.status_code == 200
        assert ad._pub_escort_manual_drive.published[-1]["action"] == "hold"
        assert ad._pub_escort_manual_drive.published[-1]["seq"] == 2

        # 4. Admin thứ 2 bị khóa khi Admin 1 đang giữ lái -> 409
        st_adm2 = client.get("/api/robot/status", headers=adm2_hdr).json()
        assert st_adm2["can_manual_control"] is False
        assert st_adm2["manual_lock_reason"] == "Admin khác đang lái"
        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "seq": 1, "hold_id": "p-2", "action": "press", "direction": "forward"}, headers=adm2_hdr).status_code == 409

        # Nhả tay (release)
        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.0, "angular_z": 0.0, "seq": 3, "hold_id": "p-1", "action": "release", "direction": "stop"}, headers=adm1_hdr).status_code == 200
        assert ad._pub_escort_manual_drive.published[-1]["action"] == "release"

        # 5. Đang dẫn khách -> khóa "Đang dẫn khách" & 409
        ad._on_escort_ui_status(DummyStringMsg(json.dumps({
            "mission_state": "NAVIGATING",
            "active_mission": {"mission_id": "m1", "destination_id": "checkin", "destination_name": "Quầy", "status": "NAVIGATING"},
            "manual_drive": {
                "supported": True,
                "available": False,
                "lock_reason": "MISSION_NAVIGATING",
                "active": False,
                "active_admin_id": None,
                "active_press_id": None,
                "directions": directions,
            },
        })))
        st_nav = client.get("/api/robot/status", headers=adm1_hdr).json()
        assert st_nav["can_manual_control"] is False
        assert st_nav["manual_lock_reason"] == "Đang dẫn khách"
        assert client.post("/api/robot/control/velocity", json={"linear_x": 0.25, "angular_z": 0.0, "seq": 1, "hold_id": "p-3", "action": "press", "direction": "forward"}, headers=adm1_hdr).status_code == 409

        # 6. Chuyến kết thúc -> tự mở lại
        ad._on_escort_ui_status(DummyStringMsg(json.dumps({
            "mission_state": "IDLE",
            "active_mission": None,
            "manual_drive": {
                "supported": True,
                "available": True,
                "lock_reason": "OK",
                "active": False,
                "active_admin_id": None,
                "active_press_id": None,
                "directions": directions,
            },
        })))
        assert client.get("/api/robot/status", headers=adm1_hdr).json()["can_manual_control"] is True
    finally:
        app.dependency_overrides.pop(get_robot_adapter, None)


def test_escort_path_accepted_during_active_mission(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "places": [{"id": "checkin", "name": "Quầy", "x": -1.0, "y": -1.8, "yaw": 0.0, "enabled": True}],
        "categories": [],
    })))
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {"mission_id": "m1", "destination_id": "checkin", "destination_name": "Quầy", "status": "NAVIGATING"},
    })))

    class DummyPos:
        def __init__(self, x, y):
            self.x = x
            self.y = y

    class DummyPose:
        def __init__(self, x, y):
            self.position = DummyPos(x, y)

    class DummyPoseStamped:
        def __init__(self, x, y):
            self.pose = DummyPose(x, y)

    class DummyHeader:
        frame_id = "map"

    class DummyPath:
        header = DummyHeader()
        poses = [DummyPoseStamped(-1.0, -0.5), DummyPoseStamped(-1.0, -1.8)]

    ad._on_path(DummyPath())
    p = ad.get_path()
    assert p is not None and len(p) == 2
    assert p[-1] == {"x": -1.0, "y": -1.8}


def test_escort_readiness_states_and_navigating_locked(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._map_version = "1-abcd"
    ad._map_png = b"png"
    ad._on_escort_places_catalog(DummyStringMsg(json.dumps({
        "places": [{"id": "gate_15", "name": "cổng 15", "x": 0.0, "y": -0.6, "yaw": 0.0, "enabled": True}],
        "categories": [],
    })))

    # 1. IDLE + locked=False -> hướng dẫn giơ tay
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({"mission_state": "IDLE"})))
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "IDLE", "locked": False, "obs_fresh": False, "session_id": "",
    })))
    r_idle = ad.get_readiness()
    assert r_idle["ready"] is False
    assert "Chưa khóa hành khách" in r_idle["reason"]

    # 2. LOCKED_WAIT_DESTINATION + locked=True + obs_fresh=True -> sẵn sàng
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "LOCKED_WAIT_DESTINATION", "locked": True, "obs_fresh": True, "session_id": "s1",
    })))
    r_ready = ad.get_readiness()
    assert r_ready["ready"] is True

    # 3. NAVIGATING + locked=True -> banner "Đang dẫn khách", không báo "Chưa khóa hành khách"
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({
        "mission_state": "NAVIGATING",
        "active_mission": {"mission_id": "m1", "destination_id": "gate_15", "destination_name": "cổng 15"},
    })))
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "NAVIGATING", "locked": True, "obs_fresh": True, "session_id": "s1",
    })))
    r_nav = ad.get_readiness()
    assert r_nav["ready"] is False
    assert r_nav["reason"] == "Đang dẫn khách"
    assert not any("Chưa khóa hành khách" in x for x in r_nav["reasons"])

    # 4. WAITING_FOR_PASSENGER -> hiển thị trạng thái chờ
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "WAITING_FOR_PASSENGER", "locked": True, "obs_fresh": False, "session_id": "s1",
    })))
    r_wait = ad.get_readiness()
    assert r_wait["ready"] is False
    assert "WAITING_FOR_PASSENGER" in r_wait["reason"]
    assert not any("Chưa khóa hành khách" in x for x in r_wait["reasons"])

    # 5. ABORTING -> hiển thị trạng thái hủy
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "ABORTING", "locked": False, "obs_fresh": False, "session_id": "s1",
    })))
    r_abort = ad.get_readiness()
    assert r_abort["ready"] is False
    assert "ABORTING" in r_abort["reason"]
    assert not any("Chưa khóa hành khách" in x for x in r_abort["reasons"])

    # 6. Mất heartbeat tracking -> báo mất tín hiệu
    ad._escort_last_tracking_mono = 0.0
    r_stale = ad.get_readiness()
    assert r_stale["ready"] is False
    assert "Mất tín hiệu" in r_stale["reason"]

    # 7. Hết chuyến -> cập nhật theo snapshot mới
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({"mission_state": "IDLE"})))
    ad._on_escort_tracking_session(DummyStringMsg(json.dumps({
        "state": "IDLE", "locked": False, "obs_fresh": True, "session_id": "",
    })))
    r_after = ad.get_readiness()
    assert r_after["ready"] is False
    assert "Chưa khóa hành khách" in r_after["reason"]


def test_escort_stt_listen_contract_and_guards(monkeypatch):
    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({"mission_state": "IDLE"})))

    class DummySttPub:
        def __init__(self, sub_count=1):
            self.published = []
            self._sub_count = sub_count

        def get_subscription_count(self):
            return self._sub_count

        def publish(self, msg):
            self.published.append(json.loads(msg.data))

    pub_stt = DummySttPub(sub_count=1)
    ad._pub_escort_stt_listen_request = pub_stt

    app.dependency_overrides[get_robot_adapter] = lambda: ad
    try:
        client = TestClient(app)
        pax1 = client.post("/api/auth/session").json()
        pax2 = client.post("/api/auth/session").json()
        pax1_hdr = {"Authorization": f"Bearer {pax1['session_token']}"}
        pax2_hdr = {"Authorization": f"Bearer {pax2['session_token']}"}

        # 1. Passenger 1 bấm mic -> HTTP chỉ xác nhận OPENING, chưa LISTENING cho tới khi ws phát LISTENING
        r1 = client.post("/api/robot/voice/start", json={"client_request_id": "stt-req-1"}, headers=pax1_hdr)
        assert r1.status_code == 200
        assert r1.json()["client_request_id"] == "stt-req-1"
        assert r1.json()["status"] == "OPENING"
        assert len(pub_stt.published) == 1
        assert pub_stt.published[0]["action"] == "start"
        assert pub_stt.published[0]["client_request_id"] == "stt-req-1"

        st_open = client.get("/api/robot/status", headers=pax1_hdr).json()
        assert st_open["voice_state"] == "OPENING"
        assert st_open["escort"]["stt_listen"]["status"] == "OPENING"
        assert st_open["escort"]["stt_listen"]["active"] is True

        # 2. Tab khác / Passenger 2 bấm khi đang OPENING -> 409 MIC_BUSY, không phát thêm request
        r2 = client.post("/api/robot/voice/start", json={"client_request_id": "stt-req-2"}, headers=pax2_hdr)
        assert r2.status_code == 409
        assert len(pub_stt.published) == 1

        # 3. Nhận OPENING rồi LISTENING từ ws rồi nhận DUPLICATE_REQUEST cùng ID -> chuyển LISTENING và tiếp tục chờ lượt gốc
        ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
            "client_request_id": "stt-req-1", "ok": True, "status": "OPENING", "transcript": "", "published_to_voice_text": False,
        })))
        st_ws_open = client.get("/api/robot/status", headers=pax1_hdr).json()
        assert st_ws_open["voice_state"] == "OPENING"
        assert st_ws_open["escort"]["stt_listen"]["active"] is True

        ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
            "client_request_id": "stt-req-1", "ok": True, "status": "LISTENING", "transcript": "", "published_to_voice_text": False,
        })))
        ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
            "client_request_id": "stt-req-1", "ok": False, "status": "DUPLICATE_REQUEST", "message": "Trùng ID",
        })))
        st_wait = client.get("/api/robot/status", headers=pax1_hdr).json()
        assert st_wait["voice_state"] == "LISTENING"
        assert st_wait["escort"]["stt_listen"]["active"] is True

        # 4. Passenger 2 không thể hủy lượt nghe của Passenger 1
        r_cancel_p2 = client.post("/api/robot/voice/cancel", json={}, headers=pax2_hdr)
        assert r_cancel_p2.status_code == 400
        assert len(pub_stt.published) == 1

        # 5. Nhận COMPLETED với published_to_voice_text=True -> chỉ hiển thị transcript, không gửi /voice/ui_request lần 2
        ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
            "client_request_id": "stt-req-1",
            "ok": True,
            "status": "COMPLETED",
            "transcript": "cổng trái",
            "published_to_voice_text": True,
        })))
        ad._on_escort_voice_say(DummyStringMsg("Đang dẫn đường tới cổng trái."))

        assert len(ad._pub_escort_ui_request.published) == 0
        st_p1 = client.get("/api/robot/status", headers=pax1_hdr).json()
        assert st_p1["voice_state"] == "IDLE"
        assert st_p1["voice_transcript"] == "cổng trái"
        assert st_p1["voice_response"] == "Đang dẫn đường tới cổng trái."
        assert st_p1["escort"]["stt_listen"]["last_result"]["transcript"] == "cổng trái"

        # Passenger 2 không thấy transcript riêng tư của Passenger 1 trên REST
        st_p2 = client.get("/api/robot/status", headers=pax2_hdr).json()
        assert st_p2["voice_transcript"] is None
        assert st_p2["voice_response"] is None
        assert st_p2["escort"]["stt_listen"]["last_result"]["transcript"] == ""
        assert st_p2["escort"]["stt_listen"]["client_request_id"] is None

        # 6. Lượt mới gặp SILENCE_TIMEOUT -> báo lỗi rõ ràng và cho phép thử lại + hủy lúc đang OPENING
        r3 = client.post("/api/robot/voice/start", json={"client_request_id": "stt-req-3"}, headers=pax1_hdr)
        assert r3.status_code == 200
        ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
            "client_request_id": "stt-req-3", "ok": False, "status": "SILENCE_TIMEOUT", "message": "Im lặng quá hạn.",
        })))
        st_err = client.get("/api/robot/status", headers=pax1_hdr).json()
        assert st_err["voice_state"] == "ERROR"
        assert "Im lặng" in st_err["escort"]["stt_listen"]["error"]

        # Thử lại sau lỗi, hủy ngay lúc OPENING bằng đúng client_request_id, và sự kiện LISTENING cũ không bật lại mic
        r4 = client.post("/api/robot/voice/start", json={"client_request_id": "stt-req-4"}, headers=pax1_hdr)
        assert r4.status_code == 200
        r_cancel_p1 = client.post("/api/robot/voice/cancel", json={}, headers=pax1_hdr)
        assert r_cancel_p1.status_code == 200
        assert pub_stt.published[-1] == {"client_request_id": "stt-req-4", "action": "cancel"}

        ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
            "client_request_id": "stt-req-4", "ok": True, "status": "LISTENING", "transcript": "", "published_to_voice_text": False,
        })))
        st_after_cancel = client.get("/api/robot/status", headers=pax1_hdr).json()
        assert st_after_cancel["voice_state"] == "IDLE"
        assert st_after_cancel["escort"]["stt_listen"]["active"] is False
    finally:
        app.dependency_overrides.pop(get_robot_adapter, None)


def test_escort_ws_broadcaster_privacy_and_no_shared_mutation(monkeypatch):
    import asyncio
    from app.auth.models import User, UserRole
    import app.ws.broadcaster as broadcaster_mod
    from app.ws.manager import ws_manager

    monkeypatch.setenv("ROBOT_PROFILE", "escort")
    ad = _create_isolated_escort_adapter()
    ad._on_escort_ui_status(DummyStringMsg(json.dumps({"mission_state": "IDLE"})))

    class DummySttPub:
        def get_subscription_count(self):
            return 1

        def publish(self, msg):
            pass

    ad._pub_escort_stt_listen_request = DummySttPub()
    ad.start_voice_session(requester_id="pax-A", client_request_id="stt-ws-1")
    ad._on_escort_stt_listen_result(DummyStringMsg(json.dumps({
        "client_request_id": "stt-ws-1",
        "ok": True,
        "status": "COMPLETED",
        "transcript": "cổng trái",
        "published_to_voice_text": True,
        "message": "Đã nhận dạng: cổng trái",
    })))
    ad._on_escort_voice_say(DummyStringMsg("Đang dẫn đường tới cổng trái."))

    class DummyWS:
        def __init__(self):
            self.sent = []

        async def send_json(self, data):
            self.sent.append(data)

    ws_b = DummyWS()
    ws_a = DummyWS()
    ws_adm = DummyWS()
    user_b = User(id="pax-B", username="pax_b", full_name="Pax B", hashed_password="x", role=UserRole.PASSENGER, session_id="pax-B")
    user_a = User(id="pax-A", username="pax_a", full_name="Pax A", hashed_password="x", role=UserRole.PASSENGER, session_id="pax-A")
    user_adm = User(id="admin", username="admin", full_name="Admin", hashed_password="x", role=UserRole.ADMIN, session_id="admin-1")

    # Đặt B trước A để chứng minh lọc của B không làm mất dữ liệu trên snapshot của A
    ws_manager.active_connections[ws_b] = user_b
    ws_manager.active_connections[ws_a] = user_a
    ws_manager.active_connections[ws_adm] = user_adm

    async def _run_once():
        task = asyncio.create_task(broadcaster_mod.telemetry_broadcaster_loop())
        try:
            for _ in range(20):
                await asyncio.sleep(0.05)
                if ws_b.sent and ws_a.sent and ws_adm.sent:
                    break
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    monkeypatch.setattr(broadcaster_mod, "get_robot_adapter", lambda: ad)
    app.dependency_overrides[get_robot_adapter] = lambda: ad
    try:
        asyncio.run(_run_once())
    finally:
        ws_manager.active_connections.pop(ws_b, None)
        ws_manager.active_connections.pop(ws_a, None)
        ws_manager.active_connections.pop(ws_adm, None)
        app.dependency_overrides.pop(get_robot_adapter, None)

    assert ws_b.sent and ws_a.sent and ws_adm.sent
    rs_b = ws_b.sent[-1]["robot_status"]
    rs_a = ws_a.sent[-1]["robot_status"]
    rs_adm = ws_adm.sent[-1]["robot_status"]

    # B không thấy transcript/phản hồi của A
    assert rs_b["voice_transcript"] is None
    assert rs_b["voice_response"] is None
    assert rs_b["escort"]["stt_listen"]["last_result"]["transcript"] == ""
    assert rs_b["escort"]["stt_listen"]["last_result"]["message"] == ""
    assert rs_b["escort"]["stt_listen"]["client_request_id"] is None

    # A và Admin vẫn thấy nguyên vẹn (không bị đột biến bởi B)
    assert rs_a["voice_transcript"] == "cổng trái"
    assert rs_a["voice_response"] == "Đang dẫn đường tới cổng trái."
    assert rs_a["escort"]["stt_listen"]["last_result"]["transcript"] == "cổng trái"
    assert rs_adm["voice_transcript"] == "cổng trái"
    assert rs_adm["escort"]["stt_listen"]["last_result"]["transcript"] == "cổng trái"



