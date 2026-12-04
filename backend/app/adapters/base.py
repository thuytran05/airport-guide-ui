from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Tuple


def compute_manual_control_access(
    st: Dict[str, Any],
    is_admin: bool,
    is_manual_controller: bool,
) -> Tuple[bool, Optional[str]]:
    """Tính quyền điều khiển tay và lý do khóa nhất quán cho cả REST API và WebSocket."""
    escort_info = st.get("escort")
    is_escort = bool(isinstance(escort_info, dict) and escort_info.get("enabled"))
    current_manual_op = st.get("manual_operator_id")

    if is_escort:
        if not is_admin:
            return False, "Yêu cầu quyền Admin"
        if not st.get("is_connected", False) or not (escort_info and escort_info.get("ws_connected")):
            return False, "Robot chưa kết nối"
        md = escort_info.get("manual_drive") if isinstance(escort_info, dict) else None
        if not isinstance(md, dict) or not md.get("supported", False):
            return False, "Hệ thống ws chưa hỗ trợ điều khiển tay"
        if md.get("active") and md.get("active_admin_id") and not is_manual_controller:
            return False, "Admin khác đang lái"
        nav_st = st.get("navigation_state")
        trk = escort_info.get("tracking") if isinstance(escort_info, dict) else None
        trk_locked = bool(isinstance(trk, dict) and (trk.get("locked") or trk.get("state") == "LOCKED_WAIT_DESTINATION"))
        if nav_st == "CANCELING":
            return False, "Đang hủy chuyến"
        if nav_st in ("NAVIGATING", "PAUSING", "PAUSED"):
            return False, "Đang dẫn khách"
        if nav_st in ("PENDING", "ACCEPTED") or trk_locked:
            return False, "Đang chờ khách"
        if not md.get("available", False):
            lock_reason = str(md.get("lock_reason") or "LOCKED")
            if lock_reason == "ESCORT_SESSION_ACTIVE":
                return False, "Đang chờ khách"
            if lock_reason.startswith("MISSION_CANCEL"):
                return False, "Đang hủy chuyến"
            if lock_reason.startswith("MISSION_"):
                return False, "Đang dẫn khách"
            if lock_reason == "ROBOT_STILL_MOVING":
                return False, "Robot chưa dừng hẳn"
            return False, f"Lái tay đang bị khóa ({lock_reason})"
        return True, None

    if not is_admin:
        return False, "Yêu cầu quyền Admin"
    if st.get("navigation_state") in ("PENDING", "ACCEPTED", "NAVIGATING", "PAUSING", "PAUSED", "CANCELING") or st.get("has_goal"):
        return False, f"Đang có chuyến dẫn đường ({st.get('navigation_state')})"
    if st.get("external_goal_active", False):
        return False, "Nav2 đang có mục tiêu điều hướng từ nguồn ngoài (RViz)"
    if not st.get("is_connected", False):
        return False, "Robot chưa kết nối"
    if st.get("is_data_stale", False):
        return False, "Dữ liệu định vị bị trễ (stale)"
    if not st.get("manual_consumer_available", False):
        return False, "Đường lệnh điều khiển tay ROS chưa có consumer tiếp nhận"
    if current_manual_op and not is_manual_controller:
        return False, "Quyền điều khiển đang thuộc về một phiên Admin khác"
    return True, None

class BaseRobotAdapter(ABC):
    @abstractmethod
    def get_status(self) -> Dict[str, Any]:
        """
        Trả về trạng thái hiện tại của robot:
        {
            "pose": {"x": float, "y": float, "theta": float} or None,
            "battery_percent": Optional[float],  # None nếu không có dữ liệu pin
            "is_connected": bool,
            "is_data_stale": bool,
            "control_mode": str,  # 'AUTO' | 'MANUAL' | 'TRANSITION' | 'FAULT'
            "navigation_state": str,  # 'IDLE' | 'ACCEPTED' | 'NAVIGATING' | 'CANCELING' | 'SUCCEEDED' | 'CANCELED' | 'FAILED' | 'UNKNOWN'
            "has_goal": bool,
            "goal_id": str,
            "destination_id": str,
            "voice_state": str,  # 'IDLE' | 'LISTENING' | 'PROCESSING' | 'SPEAKING' | 'ERROR'
            "voice_transcript": Optional[str],
            "voice_response": Optional[str],
            "message": str,
            "last_updated": int   # ms timestamp
        }
        """
        pass

    @abstractmethod
    def get_destinations(self) -> List[Dict[str, Any]]:
        """Lấy danh sách điểm đến lưu bền vững"""
        pass

    @abstractmethod
    def upsert_destination(self, destination: Dict[str, Any]) -> Dict[str, Any]:
        """Thêm hoặc sửa điểm đến qua service upsert"""
        pass

    @abstractmethod
    def delete_destination(self, destination_id: str) -> Dict[str, Any]:
        """Xóa điểm đến theo destination_id"""
        pass

    @abstractmethod
    def start_navigation(self, destination_id: str, owner_id: str) -> Dict[str, Any]:
        """Bắt đầu điều hướng tới một destination_id"""
        pass

    @abstractmethod
    def cancel_navigation(self, owner_id: str, is_admin: bool = False) -> Dict[str, Any]:
        """Hủy nhiệm vụ điều hướng hiện tại bằng cơ chế cancel của ROS action"""
        pass

    @abstractmethod
    def pause_navigation(self) -> Dict[str, Any]:
        """Tạm dừng nhiệm vụ dẫn đường hiện tại (Admin)"""
        pass

    @abstractmethod
    def resume_navigation(self) -> Dict[str, Any]:
        """Tiếp tục nhiệm vụ dẫn đường đang tạm dừng (Admin)"""
        pass

    @abstractmethod
    def get_owner_id(self) -> str:
        """Trả về ID người sở hữu chuyến đi hiện tại (rỗng nếu robot đang rảnh)"""
        pass

    @abstractmethod
    def start_voice_session(self, requester_id: str = "") -> Dict[str, Any]:
        """Gọi service Trigger /airport/voice/start trên robot và liên kết phiên hành khách"""
        pass

    @abstractmethod
    def is_voice_available(self) -> bool:
        """Kiểm tra xem node giọng nói (service trigger / topic) có sẵn sàng phục vụ hay không"""
        pass

    @abstractmethod
    def get_voice_proposal(self) -> Optional[Dict[str, Any]]:
        """Lấy đề xuất điểm đến nhận dạng được từ giọng nói hiện tại (nếu có)"""
        pass

    @abstractmethod
    def clear_voice_proposal(self) -> None:
        """Xóa đề xuất điểm đến giọng nói sau khi xác nhận, bỏ qua hoặc hết hạn"""
        pass

    def can_manual_control(self, operator_id: str = "") -> Tuple[bool, Optional[str]]:
        """
        Kiểm tra xem phiên Admin có đủ điều kiện lái tay ngay lúc này không.
        Trả về (can_drive, lock_reason).
        """
        return (True, None)

    @abstractmethod
    def set_manual_control(self, enable: bool, operator_id: str = "", force: bool = False) -> Dict[str, Any]:
        """Gọi service SetBool /airport/control/set_manual"""
        pass

    @abstractmethod
    def send_manual_velocity(
        self,
        linear_x: float,
        angular_z: float,
        operator_id: str = "",
        seq: int = 0,
        hold_id: str = ""
    ) -> Dict[str, Any]:
        """Gửi lệnh vận tốc TwistStamped vào /airport/cmd_vel_manual"""
        pass

    @abstractmethod
    def get_alerts(self) -> List[Dict[str, Any]]:
        """Lấy danh sách cảnh báo từ /airport/alerts"""
        pass

    @abstractmethod
    def get_path(self) -> Optional[List[Dict[str, float]]]:
        """Lấy danh sách các điểm trên đường đi nav_msgs/Path nếu có"""
        pass

    @abstractmethod
    def get_path_version(self) -> int:
        """Trả về số phiên bản của đường đi (tăng khi có đường đi mới hoặc khi xóa)"""
        pass

    def get_destinations_version(self) -> int:
        """Trả về số phiên bản của danh sách điểm đến (tăng khi thêm hoặc cập nhật điểm đến)"""
        return 0

    @abstractmethod
    def get_map_metadata(self) -> Optional[Dict[str, Any]]:
        """Lấy thông tin metadata của bản đồ OccupancyGrid hiện hành"""
        pass

    @abstractmethod
    def get_map_image(self, version: str) -> Optional[bytes]:
        """Lấy dữ liệu bytes PNG của đúng phiên bản bản đồ được yêu cầu"""
        pass

    def has_valid_pose(self) -> bool:
        """Kiểm tra xem robot đã có tọa độ định vị AMCL hợp lệ trong frame map hay chưa"""
        return True

    def get_readiness(self) -> Dict[str, Any]:
        """Trả về điều kiện và tính sẵn sàng dẫn đường của robot"""
        return {"ready": True, "reasons": [], "reason": "Hệ thống sẵn sàng"}

    def get_operational_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Lấy danh sách nhật ký sự kiện vận hành gần nhất (dành riêng cho Admin)"""
        from ..services.event_logger import event_logger
        return event_logger.get_events(limit=limit)

    def get_events_version(self) -> int:
        """Trả về phiên bản của bộ đệm sự kiện vận hành"""
        from ..services.event_logger import event_logger
        return event_logger.version

    def get_events_started_at(self) -> int:
        """Trả về thời điểm bắt đầu ghi nhận sự kiện (ms timestamp)"""
        from ..services.event_logger import event_logger
        return event_logger.started_at

    @abstractmethod
    def dispose(self) -> None:
        """Dọn dẹp tiến trình / kết nối khi dừng ứng dụng"""
        pass


def compute_voice_visibility(
    status: Dict[str, Any],
    user_id: Optional[str],
    session_id: Optional[str],
    is_admin: bool,
    active_proposal: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    Quy tắc hiển thị dữ liệu giọng nói dùng chung cho REST và WebSocket:
    - Admin thấy toàn bộ.
    - Passenger chỉ thấy transcript/phản hồi của đúng phiên đã kích hoạt micro.
    """
    voice_req_id = status.get("voice_requester_id") or (
        active_proposal.get("requester_id") if active_proposal else ""
    )
    if voice_req_id:
        return bool(
            is_admin
            or (user_id and user_id == voice_req_id)
            or (session_id and session_id == voice_req_id)
        )
    stt_listen = ((status.get("escort") or {}).get("stt_listen") or {})
    last_res = stt_listen.get("last_result") or {}
    has_private_voice = bool(
        status.get("voice_transcript")
        or status.get("voice_response")
        or last_res.get("transcript")
    )
    return is_admin or (not has_private_voice)


def sanitize_escort_for_user(
    escort_info: Optional[Dict[str, Any]],
    can_see_voice: bool,
) -> Optional[Dict[str, Any]]:
    """
    Trả về bản sao escort đã lọc nội dung riêng tư của lượt nghe STT cho người nhận không phải chủ lượt.
    Không sửa trực tiếp dict dùng chung để tránh làm mất dữ liệu của người gửi yêu cầu.
    """
    if not isinstance(escort_info, dict):
        return escort_info
    if can_see_voice:
        return escort_info
    stt_listen = escort_info.get("stt_listen")
    if not isinstance(stt_listen, dict):
        return escort_info

    escort_copy = dict(escort_info)
    stt_copy = dict(stt_listen)
    stt_copy["client_request_id"] = None
    stt_copy["error"] = None
    last_result = stt_copy.get("last_result")
    if isinstance(last_result, dict):
        lr_copy = dict(last_result)
        lr_copy["client_request_id"] = ""
        lr_copy["transcript"] = ""
        lr_copy["message"] = ""
        stt_copy["last_result"] = lr_copy
    escort_copy["stt_listen"] = stt_copy
    return escort_copy
