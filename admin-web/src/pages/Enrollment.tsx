import { useState, type FormEvent } from "react";
import { allMembers, api, type MemberAdminView, type PendingEnrollment } from "../api";
import { formatCode, isCompleteCode } from "../code";
import { ConfirmDialog, ErrorBanner, Notice, useLoad } from "../components/ui";
import { useI18n } from "../i18n";

type Mode = "create" | "attach";

interface Review {
  code: string;
  request: PendingEnrollment;
}

export function Enrollment() {
  const { t, formatAge, formatDateTime } = useI18n();
  const pending = useLoad(api.pendingEnrollments);
  const [code, setCode] = useState("");
  const [lookupBusy, setLookupBusy] = useState(false);
  const [lookupError, setLookupError] = useState<unknown>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [mode, setMode] = useState<Mode>("create");
  const [name, setName] = useState("");
  const [memberId, setMemberId] = useState("");
  const [members, setMembers] = useState<MemberAdminView[] | null>(null);
  const [membersError, setMembersError] = useState<unknown>(null);
  const [dialog, setDialog] = useState<"approve" | "reject" | null>(null);
  const [rejectTarget, setRejectTarget] = useState<PendingEnrollment | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function lookup(event: FormEvent) {
    event.preventDefault();
    if (!isCompleteCode(code)) return;
    setLookupBusy(true);
    setLookupError(null);
    setNotice(null);
    try {
      const request = await api.lookupByCode(code);
      setReview({ code, request });
      setMode("create");
      setName(request.display_name);
      setMemberId("");
      void loadMembers();
    } catch (err) {
      setLookupError(err);
    } finally {
      setLookupBusy(false);
    }
  }

  async function loadMembers() {
    setMembersError(null);
    try {
      setMembers((await allMembers()).filter((m) => m.status === "active"));
    } catch (err) {
      setMembersError(err);
    }
  }

  function reset() {
    setReview(null);
    setCode("");
    setDialog(null);
    setRejectTarget(null);
    setLookupError(null);
  }

  async function approve() {
    if (!review) return;
    const decision =
      mode === "create"
        ? { type: "create_member" as const, display_name: name.trim() }
        : { type: "attach_device" as const, user_id: memberId };
    const result = await api.approveByCode(review.code, review.request.request_id, decision);
    reset();
    setNotice(t("enroll.approved", { device: result.device.name, name: result.member.display_name }));
    void pending.reload();
  }

  async function reject(request: PendingEnrollment) {
    await api.rejectEnrollment(request.request_id);
    reset();
    setNotice(t("enroll.rejected"));
    void pending.reload();
  }

  const selectedMember = members?.find((m) => m.id === memberId);
  const canApprove = mode === "create" ? name.trim().length > 0 && name.trim().length <= 60 : Boolean(selectedMember);
  const deviceName = review?.request.device.name ?? "";
  const rejecting = rejectTarget ?? (dialog === "reject" ? (review?.request ?? null) : null);

  return (
    <section>
      <h1>{t("enroll.title")}</h1>
      {notice && <Notice>{notice}</Notice>}

      {!review && (
        <form className="card code-form" onSubmit={lookup}>
          <label htmlFor="enroll-code">{t("enroll.codeLabel")}</label>
          <div className="row">
            <input
              id="enroll-code"
              className="code-input"
              inputMode="numeric"
              autoComplete="off"
              placeholder="0000-0000-0000"
              aria-describedby="enroll-code-hint"
              value={code}
              onChange={(e) => setCode(formatCode(e.target.value))}
              autoFocus
            />
            <button type="submit" className="primary" disabled={!isCompleteCode(code) || lookupBusy}>
              {t("enroll.lookup")}
            </button>
          </div>
          <small id="enroll-code-hint" className="muted">
            {t("enroll.codeHint")}
          </small>
          {lookupError !== null && <ErrorBanner error={lookupError} />}
        </form>
      )}

      {review && (
        <section className="card review" aria-labelledby="review-title">
          <h2 id="review-title">{t("enroll.reviewTitle")}</h2>
          <dl className="details">
            <dt>{t("enroll.requestedName")}</dt>
            <dd className="strong">{review.request.display_name}</dd>
            <dt>{t("enroll.requestAge")}</dt>
            <dd>
              {formatAge(review.request.created_at)} ({formatDateTime(review.request.created_at)})
            </dd>
            <dt>{t("enroll.expires")}</dt>
            <dd>{formatAge(review.request.expires_at)}</dd>
            <dt>{t("enroll.device")}</dt>
            <dd>{deviceName}</dd>
            <dt>{t("enroll.osVersion")}</dt>
            <dd>{review.request.device.os_version || t("common.unknown")}</dd>
            <dt>{t("enroll.appVersion")}</dt>
            <dd>{review.request.device.app_version}</dd>
          </dl>

          <fieldset>
            <legend>{t("enroll.choice")}</legend>
            <label className="radio">
              <input type="radio" name="mode" checked={mode === "create"} onChange={() => setMode("create")} />
              {t("enroll.createNew")}
            </label>
            {mode === "create" && (
              <label className="indent">
                {t("enroll.memberName")}
                <input value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
              </label>
            )}
            <label className="radio">
              <input type="radio" name="mode" checked={mode === "attach"} onChange={() => setMode("attach")} />
              {t("enroll.attach")}
            </label>
            {mode === "attach" && (
              <div className="indent">
                {membersError !== null && <ErrorBanner error={membersError} onRetry={loadMembers} />}
                {members === null && membersError === null && <p className="muted">{t("common.loading")}</p>}
                {members?.length === 0 && <p className="muted">{t("enroll.noActiveMembers")}</p>}
                {members && members.length > 0 && (
                  <label>
                    {t("enroll.pickMember")}
                    <select value={memberId} onChange={(e) => setMemberId(e.target.value)}>
                      <option value="">{t("enroll.pickMemberPlaceholder")}</option>
                      {members.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.display_name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
            )}
          </fieldset>

          <div className="actions">
            <button type="button" onClick={reset}>
              {t("enroll.startOver")}
            </button>
            <span className="spacer" />
            <button type="button" className="danger" onClick={() => setDialog("reject")}>
              {t("enroll.reject")}
            </button>
            <button type="button" className="primary" disabled={!canApprove} onClick={() => setDialog("approve")}>
              {t("enroll.approve")}
            </button>
          </div>
        </section>
      )}

      {review && dialog === "approve" && (
        <ConfirmDialog
          title={t(mode === "create" ? "enroll.confirmCreateTitle" : "enroll.confirmAttachTitle")}
          confirmLabel={t("enroll.confirmApprove")}
          onConfirm={approve}
          onCancel={() => setDialog(null)}
        >
          {t(mode === "create" ? "enroll.confirmCreateBody" : "enroll.confirmAttachBody", {
            name: mode === "create" ? name.trim() : (selectedMember?.display_name ?? ""),
            device: deviceName,
          })}
        </ConfirmDialog>
      )}

      {rejecting && (
        <RejectDialog
          request={rejecting}
          onConfirm={reject}
          onCancel={() => {
            setDialog(null);
            setRejectTarget(null);
          }}
        />
      )}

      <h2>{t("enroll.pendingTitle")}</h2>
      <p className="muted">{t("enroll.pendingHint")}</p>
      {pending.error !== null && <ErrorBanner error={pending.error} onRetry={pending.reload} />}
      {pending.loading && !pending.data && <p className="muted">{t("common.loading")}</p>}
      {pending.data?.length === 0 && <p className="muted">{t("enroll.pendingEmpty")}</p>}
      {pending.data && pending.data.length > 0 && (
        <ul className="pending-list">
          {pending.data.map((request) => (
            <li key={request.request_id} className="card pending-item">
              <div>
                <div className="strong">{request.display_name}</div>
                <div className="muted">
                  {request.device.name} · {formatAge(request.created_at)}
                </div>
              </div>
              <button type="button" className="danger small" onClick={() => setRejectTarget(request)}>
                {t("enroll.reject")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RejectDialog({
  request,
  onConfirm,
  onCancel,
}: {
  request: PendingEnrollment;
  onConfirm: (request: PendingEnrollment) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useI18n();
  return (
    <ConfirmDialog
      title={t("enroll.confirmRejectTitle")}
      confirmLabel={t("enroll.confirmReject")}
      danger
      onConfirm={() => onConfirm(request)}
      onCancel={onCancel}
    >
      <p className="strong">{request.display_name}</p>
      {t("enroll.confirmRejectBody", { device: request.device.name })}
    </ConfirmDialog>
  );
}
