from typing import List, Dict, Any, Optional
import time
import anyio
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from ..auth.models import User, UserRole
from ..auth.dependencies import get_current_user, require_role
from ..adapters.factory import get_robot_adapter
from ..adapters.base import BaseRobotAdapter, compute_manual_control_access

router = APIRouter(prefix="/api/robot", tags=["Robot Operations"])

class NavigateRequest(BaseModel):
    destination_id: str
    client_request_id: Optional[str] = None
    allow_replace: bool = False

class VoiceTextNluRequest(BaseModel):
    text: str
    client_request_id: Optional[str] = None

class VoiceConfirmRequest(BaseModel):
    proposal_id: str
    destination_id: Optional[str] = None

class VoiceListenRequest(BaseModel):
    client_request_id: Optional[str] = None
    timeout_sec: float = 10.0

class DestinationUpsertRequest(BaseModel):
    id: str
    name: str
    map_id: str = "map"
    pose: Dict[str, Any]
    description: Optional[str] = None
    category: Optional[str] = None
    aliases: Optional[List[str]] = None
    enabled: Optional[bool] = None
    expected_revision: Optional[int] = None
    operation: Optional[str] = None
    client_request_id: Optional[str] = None


class DestinationEnabledRequest(BaseModel):
    enabled: bool
    expected_revision: Optional[int] = None
    map_id: Optional[str] = None
    client_request_id: Optional[str] = None

class ManualControlRequest(BaseModel):
    enable: bool

class VelocityCommandRequest(BaseModel):
    linear_x: float = Field(..., ge=-1.0, le=1.0)
    angular_z: float = Field(..., ge=-2.0, le=2.0)
    seq: Optional[int] = None
    hold_id: Optional[str] = None
    action: Optional[str] = None
    direction: Optional[str] = None

@router.get("/status")
async def get_robot_status(
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Lấy trạng thái tổng quan của robot (hành khách hoặc admin)"""
    st = adapter.get_status()
    owner_id = getattr(adapter, "get_owner_id", lambda: "")()
    is_admin = (current_user.role == UserRole.ADMIN)
    escort_info = st.get("escort")
    is_escort = bool(isinstance(escort_info, dict) and escort_info.get("enabled"))
    st["has_active_trip"] = bool(owner_id or (is_escort and escort_info.get("active_mission") is not None))
    st["is_owner"] = bool((owner_id and current_user and current_user.id == owner_id) or is_admin)

    # Lọc riêng tư giọng nói
    active_proposal = adapter.get_voice_proposal() if hasattr(adapter, "get_voice_proposal") else None
    voice_req_id = st.get("voice_requester_id") or (active_proposal.get("requester_id") if active_proposal else "")
    can_see_voice = False
    if voice_req_id:
        can_see_voice = bool(
            current_user and (
                current_user.role == UserRole.ADMIN or
                current_user.id == voice_req_id or
                getattr(current_user, "session_id", None) == voice_req_id
            )
        )
    elif not st.get("voice_transcript"):
        can_see_voice = True

    if not can_see_voice:
        st["voice_transcript"] = None
        st["voice_response"] = None
        if isinstance(st.get("escort"), dict) and isinstance(st["escort"].get("stt_listen"), dict):
            stt = dict(st["escort"]["stt_listen"])
            if isinstance(stt.get("last_result"), dict):
                lr = dict(stt["last_result"])
                lr["transcript"] = ""
                stt["last_result"] = lr
            st["escort"] = {**st["escort"], "stt_listen": stt}

    # Phân quyền điều khiển tay theo client
    current_manual_op = st.get("manual_operator_id")
    is_manual_controller = bool(
        current_manual_op and current_user and (
            getattr(current_user, "session_id", None) == current_manual_op or
            current_user.id == current_manual_op
        )
    )

    can_manual_control, manual_lock_reason = compute_manual_control_access(
        st,
        is_admin=(current_user.role == UserRole.ADMIN),
        is_manual_controller=is_manual_controller,
    )

    st["can_manual_control"] = can_manual_control
    st["is_manual_controller"] = is_manual_controller
    st["manual_lock_reason"] = manual_lock_reason
    return st

@router.get("/map")
async def get_map_metadata(
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Lấy thông tin metadata và định danh phiên bản của bản đồ OccupancyGrid.
    Public cho cả Hành khách và Admin.
    """
    meta = adapter.get_map_metadata()
    if not meta:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bản đồ chưa sẵn sàng hoặc chưa nhận được từ ROS."
        )
    return meta

@router.get("/map/image")
async def get_map_image(
    v: str = Query(..., description="Phiên bản bản đồ tương ứng với metadata"),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Tải ảnh PNG bản đồ theo phiên bản chỉ định.
    Nếu phiên bản không khớp hoặc đã hết hạn, trả lỗi 404 để client tải lại metadata.
    """
    png_bytes = adapter.get_map_image(v)
    if png_bytes is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy ảnh bản đồ phiên bản '{v}'. Vui lòng tải lại metadata từ /api/robot/map."
        )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=31536000, immutable"
        }
    )

@router.get("/destinations")
async def get_destinations(
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Lấy danh sách các điểm đến trên bản đồ"""
    return adapter.get_destinations()

def _raise_for_escort_admin_error(res: Dict[str, Any]) -> None:
    code = str(res.get("code") or "")
    msg = res.get("message") or "Không thể cập nhật danh mục điểm đến."
    if code in ("FORBIDDEN_ADMIN_REQUIRED", "CATALOG_READ_ONLY"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
    if code in ("REVISION_CONFLICT", "MAP_ID_MISMATCH", "TARGET_IN_ACTIVE_MISSION"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
    if code in ("WS_DISCONNECTED", "TIMEOUT", "PUBLISHER_UNAVAILABLE"):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=msg)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)


@router.post("/destinations")
async def upsert_destination(
    req: DestinationUpsertRequest,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Thêm hoặc cập nhật điểm đến (chỉ dành cho Admin đã đăng nhập)"""
    if getattr(adapter, "_escort_mode", False):
        res = await anyio.to_thread.run_sync(
            lambda: adapter.upsert_destination(req.model_dump(), is_admin=(current_user.role == UserRole.ADMIN))
        )
        if not res.get("success"):
            _raise_for_escort_admin_error(res)
        return res
    res = await anyio.to_thread.run_sync(adapter.upsert_destination, req.model_dump())
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res


@router.patch("/destinations/{destination_id}/enabled")
async def set_destination_enabled(
    destination_id: str,
    req: DestinationEnabledRequest,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Bật/tắt điểm đến (chỉ dành cho Admin đã đăng nhập)"""
    if not getattr(adapter, "_escort_mode", False):
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ bật/tắt điểm đến trong chế độ Escort.")
    res = await anyio.to_thread.run_sync(
        lambda: adapter.set_destination_enabled(
            destination_id,
            req.enabled,
            expected_revision=req.expected_revision,
            map_id=req.map_id,
            is_admin=(current_user.role == UserRole.ADMIN),
            client_request_id=req.client_request_id,
        )
    )
    if not res.get("success"):
        _raise_for_escort_admin_error(res)
    return res


@router.delete("/destinations/{destination_id}")
async def delete_destination(
    destination_id: str,
    expected_revision: Optional[int] = Query(None),
    map_id: Optional[str] = Query(None),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Xóa điểm đến theo ID (chỉ dành cho Admin đã đăng nhập)"""
    if getattr(adapter, "_escort_mode", False):
        res = await anyio.to_thread.run_sync(
            lambda: adapter.delete_destination(
                destination_id,
                expected_revision=expected_revision,
                map_id=map_id,
                is_admin=(current_user.role == UserRole.ADMIN),
            )
        )
        if not res.get("success"):
            _raise_for_escort_admin_error(res)
        return res
    res = await anyio.to_thread.run_sync(adapter.delete_destination, destination_id)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/navigate")
async def start_navigation(
    req: NavigateRequest,
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Bắt đầu chuyến dẫn đường tới điểm đến.
    Hành khách hoặc Admin đều có quyền bắt đầu chuyến.
    """
    if getattr(adapter, "_escort_mode", False):
        res = adapter.start_navigation(
            destination_id=req.destination_id,
            owner_id=current_user.id,
            client_request_id=req.client_request_id,
            allow_replace=req.allow_replace,
            is_admin=(current_user.role == UserRole.ADMIN),
        )
    else:
        res = adapter.start_navigation(destination_id=req.destination_id, owner_id=current_user.id)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/cancel")
async def cancel_navigation(
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Hủy chuyến dẫn đường hiện tại thông qua cơ chế Cancel Goal của ROS Action.
    """
    is_admin = (current_user.role == UserRole.ADMIN)
    res = adapter.cancel_navigation(owner_id=current_user.id, is_admin=is_admin)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/pause")
async def pause_navigation(
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Tạm dừng chuyến dẫn đường hiện tại (chỉ dành cho Admin đã đăng nhập).
    """
    if getattr(adapter, "_escort_mode", False):
        raise HTTPException(status_code=400, detail="Chế độ Escort không hỗ trợ tạm dừng qua web.")
    res = adapter.pause_navigation()
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/resume")
async def resume_navigation(
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Tiếp tục chuyến dẫn đường sau khi tạm dừng (chỉ dành cho Admin đã đăng nhập).
    """
    if getattr(adapter, "_escort_mode", False):
        raise HTTPException(status_code=400, detail="Chế độ Escort không hỗ trợ tiếp tục qua web.")
    res = adapter.resume_navigation()
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/voice/text")
async def send_voice_text(
    req: VoiceTextNluRequest,
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Gửi nguyên câu tiếng Việt tới bộ NLU thật của ws (/voice/ui_request type=text_nlu).
    Không chạy voice_matcher phía web trong chế độ Escort.
    """
    if not hasattr(adapter, "send_voice_text_nlu"):
        raise HTTPException(status_code=400, detail="Adapter hiện tại không hỗ trợ gửi câu tiếng Việt tới NLU ws.")
    res = adapter.send_voice_text_nlu(
        text=req.text,
        owner_id=current_user.id,
        client_request_id=req.client_request_id,
        is_admin=(current_user.role == UserRole.ADMIN),
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/voice/start")
async def start_voice_session(
    req: Optional[VoiceListenRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Kích hoạt microphone trên phần cứng robot:
    - Chế độ Escort: phát /voice/stt_listen_request tới stt_node trên ThinkPad.
    - Chế độ thường: gọi ROS Service Trigger /airport/voice/start.
    """
    requester_id = current_user.id
    if getattr(adapter, "_escort_mode", False):
        res = await anyio.to_thread.run_sync(
            adapter.start_voice_session,
            requester_id,
            req.client_request_id if req else None,
            req.timeout_sec if req else 10.0,
        )
    else:
        res = await anyio.to_thread.run_sync(adapter.start_voice_session, requester_id)
    if not res.get("success"):
        code = status.HTTP_409_CONFLICT if res.get("code") == "MIC_BUSY" else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=res.get("message"))
    return res

@router.post("/voice/cancel")
async def cancel_voice_session(
    req: Optional[VoiceListenRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Hủy lượt nghe hiện tại trên ThinkPad theo đúng client_request_id của phiên."""
    if not hasattr(adapter, "cancel_voice_session"):
        raise HTTPException(status_code=400, detail="Adapter hiện tại không hỗ trợ hủy lượt nghe.")
    res = await anyio.to_thread.run_sync(
        adapter.cancel_voice_session,
        current_user.id,
        req.client_request_id if req else None,
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/voice/confirm")
async def confirm_voice_proposal(
    req: VoiceConfirmRequest,
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Xác nhận đề xuất điểm đến từ nhận dạng giọng nói và bắt đầu điều hướng.
    Chỉ phiên hành khách đã bấm microphone (hoặc Admin) mới được quyền xác nhận.
    Chặn xác nhận lặp và kiểm tra thời hạn đề xuất. Điểm đến bắt buộc phải lấy từ đề xuất của backend.
    """
    if not hasattr(adapter, "get_voice_proposal"):
        raise HTTPException(status_code=400, detail="Adapter không hỗ trợ đề xuất giọng nói.")

    proposal = adapter.get_voice_proposal()
    if not proposal:
        raise HTTPException(status_code=400, detail="Không có đề xuất điểm đến giọng nói nào đang chờ xác nhận hoặc đề xuất đã hết hạn.")

    if proposal.get("proposal_id") != req.proposal_id:
        raise HTTPException(status_code=400, detail="Mã đề xuất không khớp hoặc đã bị thay thế bởi yêu cầu mới.")

    if proposal.get("confirmed", False):
        raise HTTPException(status_code=400, detail="Đề xuất điểm đến này đã được xác nhận trước đó.")

    # Kiểm tra quyền: Chỉ phiên đã yêu cầu (hoặc Admin) mới được xác nhận
    user_id = current_user.id
    user_sid = getattr(current_user, "session_id", None)
    req_id = proposal.get("requester_id")
    if req_id != user_id and req_id != user_sid and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Bạn không có quyền xác nhận đề xuất của hành khách khác.")

    now_ms = int(time.time() * 1000)
    if now_ms > proposal.get("expires_at", 0):
        adapter.clear_voice_proposal()
        raise HTTPException(status_code=400, detail="Đề xuất điểm đến đã hết hạn, vui lòng thực hiện lại.")

    proposal_dest_id = proposal.get("destination_id")
    if not proposal_dest_id or proposal.get("status") != "MATCHED":
        raise HTTPException(status_code=400, detail="Đề xuất giọng nói không có điểm đến xác định để xác nhận.")

    if req.destination_id and req.destination_id != proposal_dest_id:
        raise HTTPException(status_code=400, detail="Điểm đến xác nhận không khớp với điểm đến trong đề xuất được nhận dạng.")

    target_dest_id = proposal_dest_id

    # Kiểm tra lại điểm đến còn tồn tại trong hệ thống
    dests = adapter.get_destinations()
    if not any(d.get("id") == target_dest_id for d in dests):
        adapter.clear_voice_proposal()
        raise HTTPException(status_code=400, detail=f"Điểm đến '{target_dest_id}' không còn tồn tại trong hệ thống.")

    # Kiểm tra tính sẵn sàng của robot tại thời điểm xác nhận
    readiness = adapter.get_readiness() if hasattr(adapter, "get_readiness") else {"ready": True}
    if not readiness.get("ready", True):
        raise HTTPException(status_code=400, detail=f"Robot chưa sẵn sàng dẫn đường: {readiness.get('reason', 'Hệ thống bận')}")

    # Đánh dấu proposal đã xác nhận và dọn dẹp để chặn xác nhận lặp
    proposal["confirmed"] = True
    adapter.clear_voice_proposal()

    # Điều hướng tới điểm đến thông qua luồng Start Navigation chuẩn
    if getattr(adapter, "_escort_mode", False):
        res = adapter.start_navigation(
            destination_id=target_dest_id,
            owner_id=user_id,
            is_admin=(current_user.role == UserRole.ADMIN),
        )
    else:
        res = adapter.start_navigation(destination_id=target_dest_id, owner_id=user_id)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/voice/dismiss")
async def dismiss_voice_proposal(
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Bỏ qua đề xuất điểm đến từ giọng nói hiện tại.
    """
    if hasattr(adapter, "get_voice_proposal"):
        proposal = adapter.get_voice_proposal()
        user_id = current_user.id
        user_sid = getattr(current_user, "session_id", None)
        if proposal:
            req_id = proposal.get("requester_id")
            if req_id == user_id or req_id == user_sid or current_user.role == UserRole.ADMIN:
                adapter.clear_voice_proposal()
    return {"success": True, "message": "Đã bỏ qua đề xuất điểm đến."}

@router.post("/control/manual")
async def set_manual_control(
    req: ManualControlRequest,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Chuyển đổi giữa chế độ AUTO và MANUAL qua ROS Service SetBool (Admin only).
    Phân biệt phiên đăng nhập bằng session_id.
    """
    if getattr(adapter, "_escort_mode", False):
        raise HTTPException(status_code=403, detail="Điều khiển thủ công bị khóa hoàn toàn trong chế độ Escort.")
    op_id = current_user.session_id or current_user.id
    res = adapter.set_manual_control(req.enable, operator_id=op_id)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message"))
    return res

@router.post("/control/velocity")
async def send_manual_velocity(
    req: VelocityCommandRequest,
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Gửi lệnh vận tốc TwistStamped vào topic /airport/cmd_vel_manual (Admin only).
    Lệnh dừng (0, 0) luôn được chấp nhận từ bất kỳ Admin nào để bảo đảm an toàn.
    """
    op_id = current_user.session_id or current_user.id
    if getattr(adapter, "_escort_mode", False):
        res = await anyio.to_thread.run_sync(
            lambda: adapter.send_manual_velocity(
                req.linear_x,
                req.angular_z,
                operator_id=op_id,
                seq=getattr(req, "seq", 0) or 0,
                hold_id=getattr(req, "hold_id", "") or "",
                is_admin=(current_user.role == UserRole.ADMIN),
                action=getattr(req, "action", None),
                direction=getattr(req, "direction", None),
            )
        )
        if not res.get("success"):
            code = str(res.get("code") or "")
            msg = res.get("message") or "Không thể gửi lệnh điều khiển tay."
            if code in ("FORBIDDEN_ADMIN_REQUIRED", "UNSUPPORTED"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
            if (
                code in ("MANUAL_DRIVE_BUSY_OTHER_ADMIN", "ESCORT_SESSION_ACTIVE", "UNRESOLVED_GOALS_PENDING", "REQUIRE_NEW_PRESS_AFTER_UNLOCK", "ROBOT_STILL_MOVING", "BUSY", "LOCKED_BY_OTHER")
                or code.startswith("MISSION_")
            ):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
            if code in ("WS_DISCONNECTED", "TIMEOUT"):
                raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=msg)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=msg)
        return {"success": True}
    res = adapter.send_manual_velocity(
        req.linear_x,
        req.angular_z,
        operator_id=op_id,
        seq=getattr(req, "seq", 0) or 0,
        hold_id=getattr(req, "hold_id", "") or ""
    )
    if not res.get("success"):
        raise HTTPException(
            status_code=400,
            detail=res.get("message") or "Không thể gửi lệnh: Robot không ở chế độ MANUAL hoặc topic chưa sẵn sàng."
        )
    return {"success": True}

@router.get("/alerts")
async def get_alerts(
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Lấy danh sách cảnh báo chẩn đoán từ /airport/alerts (Admin only)"""
    return adapter.get_alerts()

@router.get("/admin/events")
async def get_operational_events(
    limit: int = Query(100, ge=1, le=100),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """
    Lấy danh sách nhật ký sự kiện vận hành (Admin only).
    Chỉ lưu trong bộ nhớ RAM backend (tối đa 100 sự kiện) kể từ lúc backend khởi động.
    """
    from ..services.event_logger import event_logger
    if hasattr(adapter, "get_operational_events"):
        events = adapter.get_operational_events(limit=limit)
        started_at = adapter.get_events_started_at() if hasattr(adapter, "get_events_started_at") else event_logger.started_at
        version = adapter.get_events_version() if hasattr(adapter, "get_events_version") else event_logger.version
    else:
        events = event_logger.get_events(limit=limit)
        started_at = event_logger.started_at
        version = event_logger.version

    return {
        "events": events,
        "started_at": started_at,
        "version": version,
        "total": len(events)
    }

@router.get("/path")
async def get_navigation_path(
    current_user: User = Depends(get_current_user),
    adapter: BaseRobotAdapter = Depends(get_robot_adapter)
):
    """Lấy lộ trình di chuyển Nav2 (nếu có)"""
    return adapter.get_path()
