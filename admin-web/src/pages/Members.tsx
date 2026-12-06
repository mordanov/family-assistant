import { useState, type FormEvent } from "react";
import { allMembers, api, type MemberAdminView } from "../api";
import { ConfirmDialog, ErrorBanner, useLoad } from "../components/ui";
import { useI18n } from "../i18n";

type Action = { kind: "disable" | "enable" | "revoke"; member: MemberAdminView };

export function Members({ onShowDevices }: { onShowDevices: (userId: string) => void }) {
  const { t, formatDateTime } = useI18n();
  const { data, setData, error, loading, reload } = useLoad(allMembers);
  const [action, setAction] = useState<Action | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [renameError, setRenameError] = useState<unknown>(null);

  function replace(updated: MemberAdminView) {
    setData((list) => list?.map((m) => (m.id === updated.id ? updated : m)) ?? null);
  }

  async function rename(event: FormEvent, member: MemberAdminView) {
    event.preventDefault();
    setRenameError(null);
    try {
      replace(await api.renameMember(member.id, draft.trim()));
      setEditing(null);
    } catch (err) {
      setRenameError(err);
    }
  }

  async function runAction({ kind, member }: Action) {
    if (kind === "revoke") {
      await api.revokeMemberSessions(member.id);
      await reload();
    } else {
      replace(await (kind === "disable" ? api.disableMember : api.enableMember)(member.id));
    }
    setAction(null);
  }

  const dialogText = {
    disable: ["members.confirmDisableTitle", "members.confirmDisableBody", "members.disable"],
    enable: ["members.confirmEnableTitle", "members.confirmEnableBody", "members.enable"],
    revoke: ["members.confirmRevokeTitle", "members.confirmRevokeBody", "members.revokeSessions"],
  } as const;

  return (
    <section>
      <h1>{t("members.title")}</h1>
      {error !== null && <ErrorBanner error={error} onRetry={reload} />}
      {loading && !data && <p className="muted">{t("common.loading")}</p>}
      {data?.length === 0 && <p className="muted">{t("common.empty")}</p>}
      {data && data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("members.name")}</th>
                <th>{t("members.status")}</th>
                <th>{t("members.devices")}</th>
                <th>{t("members.created")}</th>
                <th>{t("members.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((member) => (
                <tr key={member.id}>
                  <td>
                    {editing === member.id ? (
                      <form className="row" onSubmit={(e) => rename(e, member)}>
                        <input
                          aria-label={t("members.name")}
                          value={draft}
                          maxLength={60}
                          onChange={(e) => setDraft(e.target.value)}
                          autoFocus
                        />
                        <button type="submit" className="primary small" disabled={!draft.trim()}>
                          {t("common.save")}
                        </button>
                        <button type="button" className="small" onClick={() => setEditing(null)}>
                          {t("common.cancel")}
                        </button>
                        {renameError !== null && <ErrorBanner error={renameError} />}
                      </form>
                    ) : (
                      <span className="strong">{member.display_name}</span>
                    )}
                  </td>
                  <td>
                    <span className={`badge ${member.status}`}>{t(`members.status.${member.status}`)}</span>
                  </td>
                  <td>
                    <button type="button" className="link" onClick={() => onShowDevices(member.id)}>
                      {member.active_device_count}
                    </button>
                  </td>
                  <td>{formatDateTime(member.created_at)}</td>
                  <td className="row-actions">
                    <button
                      type="button"
                      className="small"
                      onClick={() => {
                        setEditing(member.id);
                        setDraft(member.display_name);
                        setRenameError(null);
                      }}
                    >
                      {t("members.rename")}
                    </button>
                    {member.status === "active" ? (
                      <button type="button" className="small danger" onClick={() => setAction({ kind: "disable", member })}>
                        {t("members.disable")}
                      </button>
                    ) : (
                      <button type="button" className="small" onClick={() => setAction({ kind: "enable", member })}>
                        {t("members.enable")}
                      </button>
                    )}
                    <button type="button" className="small" onClick={() => setAction({ kind: "revoke", member })}>
                      {t("members.revokeSessions")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {action && (
        <ConfirmDialog
          title={t(dialogText[action.kind][0])}
          confirmLabel={t(dialogText[action.kind][2])}
          danger={action.kind !== "enable"}
          onConfirm={() => runAction(action)}
          onCancel={() => setAction(null)}
        >
          {t(dialogText[action.kind][1], { name: action.member.display_name })}
        </ConfirmDialog>
      )}
    </section>
  );
}
