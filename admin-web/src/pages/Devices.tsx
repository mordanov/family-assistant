import { useCallback, useEffect, useState } from "react";
import { allMembers, api, type DeviceAdminView, type MemberAdminView } from "../api";
import { ConfirmDialog, ErrorBanner } from "../components/ui";
import { useI18n } from "../i18n";

export function Devices({ userId, onUserChange }: { userId: string | null; onUserChange: (id: string | null) => void }) {
  const { t, formatDateTime } = useI18n();
  const [members, setMembers] = useState<MemberAdminView[]>([]);
  const [devices, setDevices] = useState<DeviceAdminView[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [revoking, setRevoking] = useState<DeviceAdminView | null>(null);

  useEffect(() => {
    allMembers().then(setMembers, setError);
  }, []);

  const load = useCallback(
    async (after: string | null) => {
      setLoading(true);
      setError(null);
      try {
        const page = await api.devices(userId, after);
        setDevices((current) => (after && current ? [...current, ...page.items] : page.items));
        setCursor(page.next_cursor);
      } catch (err) {
        setError(err);
      } finally {
        setLoading(false);
      }
    },
    [userId],
  );

  useEffect(() => {
    setDevices(null);
    void load(null);
  }, [load]);

  async function revoke(device: DeviceAdminView) {
    const updated = await api.revokeDevice(device.id);
    setDevices((list) => list?.map((d) => (d.id === updated.id ? updated : d)) ?? null);
    setRevoking(null);
  }

  const memberName = (id: string) => members.find((m) => m.id === id)?.display_name ?? "—";

  return (
    <section>
      <h1>{t("devices.title")}</h1>
      <label className="filter">
        {t("devices.filter")}
        <select value={userId ?? ""} onChange={(e) => onUserChange(e.target.value || null)}>
          <option value="">{t("devices.allMembers")}</option>
          {members.map((m) => (
            <option key={m.id} value={m.id}>
              {m.display_name}
            </option>
          ))}
        </select>
      </label>
      {error !== null && <ErrorBanner error={error} onRetry={() => load(null)} />}
      {loading && !devices && <p className="muted">{t("common.loading")}</p>}
      {devices?.length === 0 && <p className="muted">{t("common.empty")}</p>}
      {devices && devices.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("devices.name")}</th>
                <th>{t("devices.member")}</th>
                <th>{t("devices.appVersion")}</th>
                <th>{t("devices.enrolled")}</th>
                <th>{t("devices.lastSeen")}</th>
                <th>{t("devices.status")}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {devices.map((device) => (
                <tr key={device.id}>
                  <td className="strong">{device.name}</td>
                  <td>{memberName(device.user_id)}</td>
                  <td>{device.app_version}</td>
                  <td>{formatDateTime(device.enrolled_at)}</td>
                  <td>{device.last_seen_at ? formatDateTime(device.last_seen_at) : t("common.never")}</td>
                  <td>
                    <span className={`badge ${device.status}`}>{t(`devices.status.${device.status}`)}</span>
                  </td>
                  <td className="row-actions">
                    {device.status === "active" && (
                      <button type="button" className="small danger" onClick={() => setRevoking(device)}>
                        {t("devices.revoke")}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cursor && (
        <button type="button" onClick={() => load(cursor)} disabled={loading}>
          {t("common.loadMore")}
        </button>
      )}
      {revoking && (
        <ConfirmDialog
          title={t("devices.confirmRevokeTitle")}
          confirmLabel={t("devices.revoke")}
          danger
          onConfirm={() => revoke(revoking)}
          onCancel={() => setRevoking(null)}
        >
          {t("devices.confirmRevokeBody", { device: revoking.name })}
        </ConfirmDialog>
      )}
    </section>
  );
}
