import React, { useState, useEffect, useMemo } from 'react';
import { useRobot } from '../../contexts/RobotContext';
import { MapView } from '../../components/MapView/MapView';
import { VoicePanel } from '../../components/VoicePanel/VoicePanel';
import styles from './Home.module.css';

const ESCORT_REASON_LABELS: Record<string, string> = {
  ESCORT_SAFETY_ABORT: 'Mất dấu hành khách / Hành khách rời khỏi vùng theo dõi',
  ESCORT_NOT_LOCKED: 'Chưa khóa hành khách (vui lòng giơ tay trước camera để bắt đầu)',
  ESCORT_NO_SESSION_ID: 'Chưa có phiên hành khách (vui lòng giơ tay trước camera để bắt đầu)',
  ESCORT_NO_HEARTBEAT: 'Mất tín hiệu từ hệ thống theo dõi hành khách',
  ESCORT_OBSERVATION_STALE: 'Dữ liệu camera theo dõi hành khách bị trễ',
  USER_CANCELED: 'Hành khách / Quản trị viên đã hủy chuyến',
  BUSY_MISSION_ACTIVE: 'Robot đang thực hiện chuyến đi khác',
  NO_CONNECTION: 'Chưa có kết nối tới hệ thống theo dõi hành khách',
  TRACKING_HEARTBEAT_TIMEOUT: 'Mất kết nối tới node theo dõi hành khách',
};

export default function PassengerHome() {
  const {
    status,
    destinations,
    path,
    startNavigation,
    cancelNavigation,
  } = useRobot();

  const [selectedDestId, setSelectedDestId] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [actionError, setActionError] = useState<string | null>(null);
  const [requestNotice, setRequestNotice] = useState<string | null>(null);
  const [lastClientReqId, setLastClientReqId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const escort = status.escort;
  const isEscort = Boolean(escort?.enabled);

  const enabledDestinations = useMemo(
    () => destinations.filter((d) => d.enabled !== false),
    [destinations]
  );

  const enabledCategories = useMemo(
    () => (escort?.categories || []).filter((c) => c.enabled !== false),
    [escort?.categories]
  );

  const filteredDestinations = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return enabledDestinations;
    return enabledDestinations.filter(
      (d) =>
        d.name.toLowerCase().includes(q) ||
        d.id.toLowerCase().includes(q) ||
        (d.aliases || []).some((a) => a.toLowerCase().includes(q))
    );
  }, [enabledDestinations, searchQuery]);

  // Nếu điểm đang chọn bị xóa khỏi hệ thống, bỏ lựa chọn đó và khóa nút "Bắt đầu dẫn đường"
  useEffect(() => {
    if (
      selectedDestId &&
      !enabledDestinations.some((d) => d.id === selectedDestId) &&
      !enabledCategories.some((c) => c.id === selectedDestId)
    ) {
      setSelectedDestId('');
    }
  }, [enabledDestinations, enabledCategories, selectedDestId]);

  const isNavigating =
    status.navigationState === 'NAVIGATING' ||
    status.navigationState === 'ACCEPTED' ||
    status.navigationState === 'PENDING' ||
    status.navigationState === 'PAUSING' ||
    status.navigationState === 'PAUSED' ||
    status.navigationState === 'CANCELING';
  const isCanceling = status.navigationState === 'CANCELING';

  // Xóa thông báo "Đã gửi yêu cầu" khi Voice đã xác nhận chuyển trạng thái hoặc từ chối
  useEffect(() => {
    if (isEscort && (isNavigating || escort?.last_feedback?.client_request_id === lastClientReqId)) {
      if (escort?.last_feedback?.event === 'REJECTED' && escort.last_feedback.client_request_id === lastClientReqId) {
        setRequestNotice(null);
      } else if (isNavigating) {
        setRequestNotice(null);
      }
    }
  }, [isEscort, isNavigating, escort?.last_feedback, lastClientReqId]);

  // Lý do khóa nút Bắt đầu (nếu có) để hiển thị tooltip/thông báo rõ ràng
  let startDisabledReason = '';
  if (isEscort) {
    if (!escort?.ws_connected || !status.isConnected) {
      startDisabledReason = 'Mất kết nối tới hệ thống điều phối ws';
    } else if (escort.catalog_stale) {
      startDisabledReason = 'Danh mục điểm đến từ ws đang cũ, tạm khóa khởi hành';
    } else if (!selectedDestId) {
      startDisabledReason = 'Vui lòng chọn một điểm đến trong danh sách';
    } else if (isNavigating) {
      startDisabledReason = 'Robot đang thực hiện một chuyến đi khác';
    } else if (escort.tracking?.stale || !escort.tracking?.locked || escort.tracking?.state !== 'LOCKED_WAIT_DESTINATION') {
      startDisabledReason = 'Hãy giơ tay trước camera của robot để khóa hành khách trước khi khởi hành';
    }
  } else {
    if (!status.isConnected) {
      startDisabledReason = 'Chưa kết nối với hệ thống robot';
    } else if (status.controlMode === 'MANUAL') {
      startDisabledReason = 'Robot đang ở chế độ điều khiển thủ công (MANUAL)';
    } else if (!status.pose) {
      startDisabledReason = 'Chưa có vị trí định vị robot từ AMCL';
    } else if (status.isDataStale) {
      startDisabledReason = 'Dữ liệu vị trí robot chưa cập nhật';
    } else if (!selectedDestId) {
      startDisabledReason = 'Vui lòng chọn một điểm đến trong danh sách';
    } else if (isNavigating) {
      startDisabledReason = 'Robot đang thực hiện một chuyến đi khác';
    }
  }

  const STATE_LABELS: Record<string, string> = {
    IDLE: isEscort ? 'Chờ chọn điểm đến' : 'Sẵn sàng đón khách',
    PENDING: 'Đang gửi yêu cầu...',
    ACCEPTED: 'Đã xác nhận lộ trình',
    NAVIGATING: 'Đang dẫn đường',
    PAUSING: 'Đang tạm dừng chuyến đi...',
    PAUSED: 'Chuyến đi đang tạm dừng',
    CANCELING: 'Đang dừng và hủy chuyến...',
    SUCCEEDED: 'Đã tới đích',
    CANCELED: 'Chuyến đi đã hủy',
    FAILED: 'Dẫn đường thất bại',
  };

  const activeDest =
    enabledDestinations.find((d) => d.id === status.destinationId) ||
    enabledCategories.find((c) => c.id === status.destinationId);

  const escortTrackingBadge = useMemo(() => {
    if (!isEscort || !escort) return null;
    const t = escort.tracking;
    if (!escort.ws_connected) {
      return { text: 'Mất kết nối tới hệ thống ws', tone: 'warn' };
    }
    if (t.stale) {
      return { text: 'Mất tín hiệu camera theo dõi hành khách', tone: 'warn' };
    }
    if (t.state === 'WAITING_FOR_PASSENGER') {
      return { text: 'Đang chờ khách di chuyển theo robot...', tone: 'waiting' };
    }
    if (t.locked && t.state === 'LOCKED_WAIT_DESTINATION') {
      return { text: 'Đã khóa khách — Hãy chọn điểm đến bên dưới hoặc nhập câu tiếng Việt', tone: 'locked' };
    }
    if (t.locked) {
      return { text: `Đang theo dõi hành khách (${t.state})`, tone: 'locked' };
    }
    return { text: 'Hãy giơ tay trước camera của robot để bắt đầu', tone: 'idle' };
  }, [isEscort, escort]);

  const terminalReasonText = useMemo(() => {
    if (!isEscort || !escort?.last_terminal_mission || isNavigating) return null;
    const tm = escort.last_terminal_mission;
    const reasonCode = tm.reason || '';
    const humanReason = ESCORT_REASON_LABELS[reasonCode] || reasonCode;
    if (tm.status === 'SUCCEEDED') {
      return `Đã tới đích: ${tm.destination_name || tm.destination_id}`;
    }
    if (tm.status === 'CANCELED' || tm.status === 'ABORTED' || tm.status === 'FAILED') {
      return humanReason
        ? `Chuyến đi (${tm.destination_name || tm.destination_id}) đã hủy: ${humanReason}`
        : `Chuyến đi (${tm.destination_name || tm.destination_id}) đã kết thúc (${tm.status})`;
    }
    return null;
  }, [isEscort, escort?.last_terminal_mission, isNavigating]);

  const handleStart = async () => {
    if (!selectedDestId || isSubmitting) return;
    setActionError(null);
    setRequestNotice(null);
    setIsSubmitting(true);
    const res = await startNavigation(selectedDestId);
    setIsSubmitting(false);
    if (!res.success) {
      setActionError(res.message || 'Không thể bắt đầu chuyến dẫn đường.');
    } else if (isEscort) {
      setLastClientReqId(res.client_request_id || null);
      setRequestNotice(res.message || 'Đã gửi yêu cầu tới hệ thống điều phối ws.');
    }
  };

  const handleCancel = async () => {
    setActionError(null);
    setIsSubmitting(true);
    const res = await cancelNavigation();
    setIsSubmitting(false);
    if (!res.success) {
      setActionError(res.message || 'Không thể hủy chuyến.');
    }
  };

  return (
    <div className={styles.container}>
      {/* Cảnh báo mất kết nối nếu có */}
      {!status.isConnected && (
        <div className={styles.alertBanner}>
          ⚠️ Mất kết nối tới robot dẫn đường. Hệ thống đang tự động thử kết nối lại...
        </div>
      )}

      {status.controlMode === 'MANUAL' && (
        <div className={styles.manualNotice}>
          ℹ️ Robot hiện đang được điều khiển thủ công bởi Quản trị viên. Chức năng tự động tạm khóa.
        </div>
      )}

      {isEscort && escortTrackingBadge && (
        <div className={`${styles.escortBanner} ${styles[`escort_${escortTrackingBadge.tone}`] || ''}`}>
          <strong>Trạng thái đồng hành:</strong> {escortTrackingBadge.text}
        </div>
      )}

      {isEscort && escort?.catalog_stale && (
        <div className={styles.alertBanner}>
          ⚠️ Mất kết nối nguồn danh mục từ hệ thống điều phối ws (đang hiển thị dữ liệu cũ). Khởi hành tạm khóa.
        </div>
      )}

      <div className={styles.mainGrid}>
        {/* Cột trái: Chọn điểm đến & Điều khiển chuyến */}
        <div className={styles.sidebar}>
          <div className={styles.card}>
            <h2 className={styles.cardTitle}>1. Chọn Điểm Đến</h2>
            {isEscort && enabledCategories.length > 0 && (
              <div className={styles.categoryRow}>
                {enabledCategories.map((cat) => (
                  <button
                    key={cat.id}
                    type="button"
                    className={`${styles.categoryChip} ${selectedDestId === cat.id ? styles.selected : ''}`}
                    onClick={() => {
                      if (!isNavigating) setSelectedDestId(cat.id);
                    }}
                    disabled={isNavigating}
                    title={cat.description || cat.name}
                  >
                    📍 {cat.name} (gần nhất)
                  </button>
                ))}
              </div>
            )}
            {isEscort && enabledDestinations.length > 0 && (
              <input
                type="text"
                className={styles.searchInput}
                placeholder="Tìm nhanh điểm đến (VD: cổng 15, check-in)..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            )}
            {filteredDestinations.length === 0 ? (
              <p className={styles.emptyText}>
                {isEscort
                  ? 'Chưa có điểm đến nào từ danh mục hệ thống điều phối ws.'
                  : 'Chưa có điểm đến nào được cấu hình trong hệ thống.'}
              </p>
            ) : (
              <div className={styles.destList}>
                {filteredDestinations.map((dest) => (
                  <button
                    key={dest.id}
                    className={`${styles.destItem} ${selectedDestId === dest.id ? styles.selected : ''}`}
                    onClick={() => {
                      if (!isNavigating) setSelectedDestId(dest.id);
                    }}
                    disabled={isNavigating}
                  >
                    <span className={styles.destName}>{dest.name}</span>
                    <span className={styles.destCoord}>
                      ({dest.pose.position.x.toFixed(1)}m, {dest.pose.position.y.toFixed(1)}m)
                    </span>
                  </button>
                ))}
              </div>
            )}

            {/* Trạng thái nhiệm vụ */}
            <div className={styles.statusSection}>
              <h3 className={styles.subTitle}>Trạng thái chuyến đi</h3>
              <div className={styles.statusBox}>
                <div className={styles.statusRow}>
                  <span>Trạng thái:</span>
                  <strong className={styles[status.navigationState.toLowerCase()] || styles.idle}>
                    {STATE_LABELS[status.navigationState] || status.navigationState}
                  </strong>
                </div>
                {activeDest && (
                  <div className={styles.statusRow} style={{ marginTop: '6px' }}>
                    <span>Điểm đến:</span>
                    <strong>{activeDest.name}</strong>
                  </div>
                )}
                {status.distanceRemaining !== null && status.distanceRemaining !== undefined && (
                  <div className={styles.statusRow} style={{ marginTop: '6px' }}>
                    <span>Khoảng cách còn lại:</span>
                    <strong>~{status.distanceRemaining.toFixed(1)} m</strong>
                  </div>
                )}
                {terminalReasonText && (
                  <p className={styles.statusMessage}>{terminalReasonText}</p>
                )}
                {!terminalReasonText && status.message && (
                  <p className={styles.statusMessage}>{status.message}</p>
                )}
              </div>

              {requestNotice && (
                <div className={styles.infoNotice}>{requestNotice}</div>
              )}

              {isEscort && escort?.last_feedback?.event === 'REJECTED' && (
                <div className={styles.errorText}>
                  ⚠️ Yêu cầu bị từ chối:{' '}
                  {ESCORT_REASON_LABELS[escort.last_feedback.status] ||
                    escort.last_feedback.message ||
                    escort.last_feedback.status}
                </div>
              )}

              {actionError && <div className={styles.errorText}>{actionError}</div>}

              {/* Nút thao tác */}
              <div className={styles.actions}>
                {!isNavigating ? (
                  <button
                    className={styles.primaryBtn}
                    onClick={handleStart}
                    disabled={Boolean(startDisabledReason) || isSubmitting}
                    title={startDisabledReason || 'Bắt đầu chuyến đi'}
                  >
                    {isSubmitting ? 'Đang gửi lệnh...' : 'Bắt Đầu Dẫn Đường'}
                  </button>
                ) : status.isOwner ? (
                  <button
                    className={styles.cancelBtn}
                    onClick={handleCancel}
                    disabled={isCanceling || isSubmitting}
                    title="Dừng robot và hủy chuyến dẫn đường của bạn"
                  >
                    {isCanceling ? 'Đang dừng và hủy...' : 'Hủy Chuyến Đi'}
                  </button>
                ) : (
                  <div className={styles.otherPassengerNotice}>
                    <span>ℹ️ Robot đang thực hiện chuyến đi của hành khách khác.</span>
                  </div>
                )}
              </div>
              {!isNavigating && startDisabledReason && (
                <p className={styles.disabledHelpText}>ℹ️ {startDisabledReason}</p>
              )}
            </div>
          </div>

          {/* Bảng tương tác giọng nói */}
          <VoicePanel />
        </div>

        {/* Cột phải: Bản đồ hiển thị */}
        <div className={styles.mapArea}>
          <div className={styles.mapHeader}>
            <span className={styles.mapTitle}>Sơ đồ vị trí & Đường đi</span>
            <span className={styles.mapHelp}>Kéo chuột để di chuyển • Lăn chuột để phóng to</span>
          </div>
          <div className={styles.mapWrapper}>
            <MapView
              backgroundMode="passenger"
              robotPose={status.pose}
              destinations={destinations}
              selectedDestinationId={selectedDestId}
              path={path}
              onDestinationSelect={(id) => {
                if (!isNavigating) setSelectedDestId(id);
              }}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
