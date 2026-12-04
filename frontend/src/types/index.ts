// ===== Định nghĩa kiểu dữ liệu chuẩn (Domain Types) =====

// 1. Phân quyền người dùng (2 vai trò)
export type UserRole = 'passenger' | 'admin';

export interface User {
  id: string;
  username: string;
  fullName: string;
  role: UserRole;
}

// 2. Điểm đến lưu bền vững (Khớp với ROS Destination.msg)
export interface DestinationPose {
  position: {
    x: number;
    y: number;
    z: number;
  };
  orientation: {
    x: number;
    y: number;
    z: number;
    w: number;
  };
}

export interface Destination {
  id: string;
  name: string;
  description?: string;
  category?: string;
  enabled?: boolean;
  aliases?: string[];
  map_id: string;
  pose: DestinationPose;
}

export interface EscortCategory {
  id: string;
  name: string;
  description?: string;
  enabled: boolean;
  members: string[];
}

export interface EscortTrackingState {
  state: string;
  locked: boolean;
  obs_fresh: boolean;
  session_id: string | null;
  reason_code: string;
  target_distance_m?: number | null;
  target_bearing_rad?: number | null;
  stale: boolean;
}

export interface EscortMission {
  mission_id: string;
  client_request_id?: string | null;
  request_id?: string | null;
  destination_id: string;
  destination_name: string;
  session_id?: string | null;
  goal_attempt_id?: string | null;
  nav2_uuid?: string | null;
  status: string;
  reason?: string | null;
  abort_request_id?: string | null;
  finished_at?: number | null;
}

export interface EscortFeedback {
  event: string;
  status: string;
  client_request_id?: string;
  request_id?: string | null;
  mission_id?: string;
  destination_id?: string | null;
  destination_name?: string | null;
  message?: string;
  duplicate?: boolean;
  received_at?: number;
}

export interface ManualDriveDirection {
  linear_x: number;
  angular_z: number;
  label?: string;
}

export interface ManualDriveInfo {
  supported: boolean;
  available: boolean;
  lock_reason?: string;
  active: boolean;
  active_admin_id?: string | null;
  active_press_id?: string | null;
  hold_timeout_sec?: number;
  directions?: Record<string, ManualDriveDirection>;
}

export interface EscortStatus {
  enabled: boolean;
  ws_connected: boolean;
  catalog_read_only: boolean;
  catalog_stale: boolean;
  catalog_source_file?: string | null;
  map_id?: string | null;
  revision?: number | null;
  admin_write_enabled?: boolean;
  manual_drive?: ManualDriveInfo | null;
  categories: EscortCategory[];
  supported_actions: string[];
  mission_state: string;
  active_mission: EscortMission | null;
  last_terminal_mission: EscortMission | null;
  recent_requests: Record<string, any>[];
  last_feedback: EscortFeedback | null;
  tracking: EscortTrackingState;
  stt_listen?: EscortSttListenState | null;
}

export interface EscortSttListenState {
  available: boolean;
  active: boolean;
  status: string;
  client_request_id?: string | null;
  error?: string | null;
  last_result?: {
    client_request_id?: string;
    ok: boolean;
    status: string;
    transcript: string;
    published_to_voice_text: boolean;
    message?: string;
    backend?: string;
    device?: number | string;
    timestamp?: number;
  } | null;
}

// 3. Trạng thái Robot (Khớp với ROS RobotState.msg & Telemetry)
export interface RobotPose {
  x: number;
  y: number;
  theta: number; // radian
}

export type ControlMode = 'AUTO' | 'MANUAL' | 'TRANSITION' | 'FAULT';

export type NavigationState =
  | 'IDLE'
  | 'PENDING'
  | 'ACCEPTED'
  | 'NAVIGATING'
  | 'PAUSING'
  | 'PAUSED'
  | 'CANCELING'
  | 'SUCCEEDED'
  | 'CANCELED'
  | 'FAILED'
  | 'UNKNOWN';

export type VoiceState = 'IDLE' | 'OPENING' | 'LISTENING' | 'PROCESSING' | 'SPEAKING' | 'ERROR';

export interface VoiceProposal {
  proposal_id: string;
  destination_id?: string | null;
  destination_name?: string | null;
  status: 'MATCHED' | 'NO_MATCH' | 'AMBIGUOUS';
  transcript?: string | null;
  created_at: number;
}

export interface RobotStatus {
  pose: RobotPose | null;
  frame_id?: string;
  stamp?: {
    sec: number;
    nanosec: number;
  } | null;
  batteryPercent: number | null; // null nếu chưa có dữ liệu đo
  isConnected: boolean;
  isDataStale: boolean;
  simClockStalled?: boolean;
  mapVersion?: string | null;
  controlMode: ControlMode;
  navigationState: NavigationState;
  hasGoal: boolean;
  goalId: string;
  tripId?: string;
  destinationId: string;
  isOwner?: boolean;
  hasActiveTrip?: boolean;
  distanceRemaining?: number | null;
  estimatedTimeRemaining?: number | null;
  voiceState: VoiceState;
  voiceTranscript: string | null;
  voiceResponse: string | null;
  voiceAvailable?: boolean;
  voiceProposal?: VoiceProposal | null;
  message: string;
  destinationsVersion?: number;
  manualConsumerAvailable?: boolean;
  manualOperatorId?: string | null;
  canManualControl?: boolean;
  isManualController?: boolean;
  manualLockReason?: string | null;
  readiness?: {
    ready: boolean;
    reasons: string[];
    reason?: string;
  } | null;
  escort?: EscortStatus | null;
  lastUpdated: number;
}

// 4. Sự kiện vận hành dành cho Admin (Bộ đệm RAM tối đa 100 sự kiện)
export interface OperationalEvent {
  id: string;
  timestamp: number;
  level: 'INFO' | 'WARN' | 'ERROR' | 'SUCCESS';
  category: 'SYSTEM' | 'CONNECTION' | 'NAVIGATION' | 'CONTROL';
  message: string;
  details?: Record<string, any>;
}

// 5. Cảnh báo chẩn đoán từ /airport/alerts (Khớp DiagnosticStatus.msg)
export interface AlertItem {
  name: string;
  level: number; // 0=OK, 1=WARN, 2=ERROR, 3=STALE
  message: string;
  hardware_id: string;
}

// 5. Điểm trên đường đi Nav2
export interface PathPoint {
  x: number;
  y: number;
}

// 6. Bản đồ OccupancyGrid 2D từ /map
export interface MapMetadata {
  width: number;
  height: number;
  resolution: number;
  origin_x: number;
  origin_y: number;
  origin_yaw: number;
}

export interface MapData {
  status: string;
  map_version: string;
  frame_id: string;
  stamp?: {
    sec: number;
    nanosec: number;
  };
  metadata: MapMetadata;
  image_url: string;
  imageBlobUrl?: string;
}

// 7. Chế độ hiển thị ảnh nền bản đồ (Bản đồ ROS và Sơ đồ hành khách)
export type MapBackgroundMode = 'ros' | 'passenger';
