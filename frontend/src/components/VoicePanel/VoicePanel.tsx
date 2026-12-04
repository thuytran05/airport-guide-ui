import React, { useState } from 'react';
import { useRobot } from '../../contexts/RobotContext';
import styles from './VoicePanel.module.css';

export const VoicePanel: React.FC = () => {
  const { status, startVoiceSession, cancelVoiceSession, confirmVoiceProposal, dismissVoiceProposal } = useRobot();
  const [triggerError, setTriggerError] = useState<string | null>(null);
  const [isCalling, setIsCalling] = useState(false);
  const [pendingReqId, setPendingReqId] = useState<string | null>(null);
  const [isCanceling, setIsCanceling] = useState(false);
  const [isConfirming, setIsConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);

  const escort = status.escort;
  const isEscort = Boolean(escort?.enabled);
  const sttListen = escort?.stt_listen;

  const isAvailable = isEscort
    ? Boolean(status.isConnected && escort?.ws_connected && (sttListen?.available ?? status.voiceAvailable))
    : Boolean(status.voiceAvailable);
  const isListening = status.voiceState === 'LISTENING' || (Boolean(sttListen?.active) && sttListen?.status === 'LISTENING');
  const isOpening = !isListening && (status.voiceState === 'OPENING' || (Boolean(sttListen?.active) && sttListen?.status === 'OPENING') || isCalling);
  const isBusy =
    isOpening ||
    isListening ||
    status.voiceState === 'PROCESSING' ||
    status.voiceState === 'SPEAKING';

  const isDisabled = !isAvailable || isBusy;
  const activeListenReqId = sttListen?.client_request_id || pendingReqId;

  const handleMicClick = async () => {
    if (isDisabled) return;
    setTriggerError(null);
    setConfirmError(null);
    setPendingReqId(null);
    setIsCalling(true);
    try {
      const res = await startVoiceSession();
      if (res.client_request_id) {
        setPendingReqId(res.client_request_id);
      }
      if (!res.success) {
        setTriggerError(res.message || 'Không thể kích hoạt lượt nghe.');
      }
    } catch (err: any) {
      setTriggerError(err?.message || 'Lỗi khi gửi yêu cầu kích hoạt microphone.');
    } finally {
      setIsCalling(false);
    }
  };

  const handleCancelListen = async () => {
    if (!isEscort || !activeListenReqId || isCanceling) return;
    setIsCanceling(true);
    try {
      const res = await cancelVoiceSession(activeListenReqId);
      if (res.success) {
        setPendingReqId(null);
      } else if (res.message) {
        setTriggerError(res.message);
      }
    } catch (err: any) {
      setTriggerError(err?.message || 'Lỗi khi hủy lượt nghe.');
    } finally {
      setIsCanceling(false);
    }
  };

  const handleConfirmProposal = async () => {
    if (!status.voiceProposal || isConfirming) return;
    setIsConfirming(true);
    setConfirmError(null);
    try {
      const res = await confirmVoiceProposal(
        status.voiceProposal.proposal_id,
        status.voiceProposal.destination_id || undefined
      );
      if (!res.success) {
        setConfirmError(res.message || 'Không thể bắt đầu dẫn đường tới điểm đến.');
      }
    } catch (err: any) {
      setConfirmError(err?.message || 'Lỗi khi gửi xác nhận.');
    } finally {
      setIsConfirming(false);
    }
  };

  const handleDismissProposal = async () => {
    setConfirmError(null);
    await dismissVoiceProposal();
  };

  const getStatusText = () => {
    if (isEscort && (!status.isConnected || !escort?.ws_connected)) {
      return 'Mất kết nối tới hệ thống ROS / ws.';
    }
    if (!isAvailable) {
      return isEscort
        ? 'Micro ThinkPad chưa sẵn sàng (stt_node chưa chạy).'
        : 'Micro robot chưa sẵn sàng.';
    }
    if (isListening) {
      return '🎤 Đang nghe — mời bạn nói';
    }
    if (isOpening) {
      return '⏳ Đang mở micro…';
    }
    switch (status.voiceState) {
      case 'PROCESSING':
        return '⚙️ Đang xử lý yêu cầu giọng nói...';
      case 'SPEAKING':
        return '🔊 Robot đang phát âm thanh phản hồi...';
      case 'ERROR':
        return sttListen?.error || '⚠️ Trợ lý giọng nói gặp sự cố tạm thời. Bấm micro để thử lại.';
      case 'IDLE':
      default:
        if (isEscort && sttListen?.status === 'COMPLETED') {
          return '✓ Đã nhận dạng xong. Bấm micro nếu cần nói tiếp (VD: "Đồng ý").';
        }
        return isEscort
          ? 'Bấm nút micro một lần rồi nói vào micro ThinkPad'
          : 'Nhấn nút microphone để bắt đầu trò chuyện với robot';
    }
  };

  const getButtonTitle = () => {
    if (!isAvailable) {
      return isEscort ? 'Micro ThinkPad hiện chưa sẵn sàng' : 'Trợ lý giọng nói hiện chưa sẵn sàng';
    }
    if (isBusy) {
      return 'Đang trong lượt nghe trên micro ThinkPad';
    }
    return isEscort ? 'Bấm để nói (micro ThinkPad trên ROS)' : 'Bấm để nói (microphone trên robot)';
  };

  const activeError = triggerError || (isEscort && status.voiceState === 'ERROR' ? sttListen?.error || null : null);
  const proposal = status.voiceProposal;
  const displayState = !isAvailable ? 'OFFLINE' : isListening ? 'LISTENING' : isOpening ? 'OPENING' : status.voiceState;

  return (
    <div className={styles.voiceCard}>
      <div className={styles.header}>
        <span className={styles.title}>Trợ lý Giọng nói Robot</span>
        <span
          className={`${styles.stateBadge} ${
            !isAvailable ? styles.offline : styles[displayState.toLowerCase()] || styles.idle
          }`}
        >
          {displayState}
        </span>
      </div>

      {!isAvailable && (
        <div className={styles.offlineBanner}>
          <span>{isEscort ? '⚠️ Micro ThinkPad chưa sẵn sàng' : '⚠️ Micro robot chưa sẵn sàng'}</span>
        </div>
      )}

      <div className={styles.micSection}>
        <button
          className={`${styles.micButton} ${isBusy && isAvailable ? styles.active : ''}`}
          onClick={handleMicClick}
          disabled={isDisabled}
          title={getButtonTitle()}
          aria-label={getButtonTitle()}
        >
          <svg viewBox="0 0 24 24" width="32" height="32" fill="currentColor">
            <path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3z" />
            <path d="M17 11c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08c3.39-.49 6-3.39 6-6.92h-2z" />
          </svg>
        </button>
        <p className={styles.statusDescription}>{getStatusText()}</p>
        {isEscort && (isOpening || isListening) && activeListenReqId && (
          <button
            type="button"
            className={styles.dismissSmallBtn}
            onClick={handleCancelListen}
            disabled={isCanceling}
          >
            {isCanceling ? 'Đang hủy...' : 'Hủy nghe'}
          </button>
        )}
      </div>

      {activeError && (
        <div className={styles.errorMessage}>
          <span>{activeError}</span>
        </div>
      )}

      {/* Đề xuất điểm đến từ nhận dạng giọng nói cần xác nhận */}
      {proposal && proposal.status === 'MATCHED' && (
        <div className={styles.proposalCard}>
          <div className={styles.proposalHeader}>
            <span className={styles.proposalIcon}>📍</span>
            <span className={styles.proposalTitle}>Xác Nhận Điểm Đến</span>
          </div>
          <p className={styles.proposalQuestion}>
            Bạn muốn đến <strong>{proposal.destination_name}</strong>?
          </p>
          <div className={styles.proposalActions}>
            <button
              type="button"
              className={styles.confirmBtn}
              onClick={handleConfirmProposal}
              disabled={isConfirming || status.navigationState !== 'IDLE'}
              title={status.navigationState !== 'IDLE' ? 'Robot đang thực hiện chuyến đi' : 'Bấm để robot dẫn đường'}
            >
              {isConfirming ? 'Đang gửi lệnh...' : '✓ Xác nhận'}
            </button>
            <button
              type="button"
              className={styles.dismissBtn}
              onClick={handleDismissProposal}
              disabled={isConfirming}
              title="Bỏ qua đề xuất này"
            >
              ✕ Bỏ qua
            </button>
          </div>
          {confirmError && (
            <div className={styles.confirmErrorMessage}>
              <span>{confirmError}</span>
            </div>
          )}
        </div>
      )}

      {proposal && proposal.status === 'NO_MATCH' && (
        <div className={styles.proposalNotice}>
          <p className={styles.proposalNoticeText}>
            ⚠️ Không tìm thấy điểm đến phù hợp với yêu cầu: <em>"{proposal.transcript}"</em>. Vui lòng chọn lại điểm đến từ danh sách.
          </p>
          <button type="button" className={styles.dismissSmallBtn} onClick={handleDismissProposal}>
            Đã hiểu
          </button>
        </div>
      )}

      {proposal && proposal.status === 'AMBIGUOUS' && (
        <div className={styles.proposalNotice}>
          <p className={styles.proposalNoticeText}>
            ⚠️ Tìm thấy nhiều điểm đến trùng khớp với yêu cầu: <em>"{proposal.transcript}"</em>. Vui lòng chọn trực tiếp từ danh sách điểm đến.
          </p>
          <button type="button" className={styles.dismissSmallBtn} onClick={handleDismissProposal}>
            Đã hiểu
          </button>
        </div>
      )}

      {/* Hiển thị transcript & response nhận từ ROS nếu có */}
      {(status.voiceTranscript || status.voiceResponse) && (
        <div className={styles.dialogBox}>
          {status.voiceTranscript && (
            <div className={styles.transcriptRow}>
              <strong>Bạn đã nói:</strong>
              <p>"{status.voiceTranscript}"</p>
            </div>
          )}
          {status.voiceResponse && (
            <div className={styles.responseRow}>
              <strong>Robot phản hồi:</strong>
              <p>{status.voiceResponse}</p>
            </div>
          )}
        </div>
      )}

      <div className={styles.footerNote}>
        <small>
          {isEscort
            ? '💡 Giọng nói được thu trực tiếp qua micro ThinkPad trên ROS. Trình duyệt không thu âm và không xin quyền micro.'
            : '💡 Giọng nói được xử lý trực tiếp qua microphone trên thân robot. Trình duyệt không thu âm microphone máy tính.'}
        </small>
      </div>
    </div>
  );
};
