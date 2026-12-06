import { useCallback, useEffect, useState } from "react";
import { api, type AuditEvent } from "../api";
import { ErrorBanner } from "../components/ui";
import { useI18n } from "../i18n";

export function Audit() {
  const { t, formatDateTime } = useI18n();
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async (after: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const page = await api.auditEvents(after);
      setEvents((current) => (after && current ? [...current, ...page.items] : page.items));
      setCursor(page.next_cursor);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(null);
  }, [load]);

  return (
    <section>
      <h1>{t("audit.title")}</h1>
      {error !== null && <ErrorBanner error={error} onRetry={() => load(cursor)} />}
      {loading && !events && <p className="muted">{t("common.loading")}</p>}
      {events?.length === 0 && <p className="muted">{t("common.empty")}</p>}
      {events && events.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("audit.time")}</th>
                <th>{t("audit.actor")}</th>
                <th>{t("audit.action")}</th>
                <th>{t("audit.target")}</th>
                <th>{t("audit.outcome")}</th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td className="nowrap">{formatDateTime(event.occurred_at)}</td>
                  <td>
                    {event.actor.label}
                    <div className="muted">{event.actor.type}</div>
                  </td>
                  <td>
                    <code>{event.action}</code>
                  </td>
                  <td className="muted">{event.target_type ?? "—"}</td>
                  <td>
                    <span className={`badge ${event.outcome}`}>{t(`audit.outcome.${event.outcome}`)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cursor && (
        <button type="button" onClick={() => load(cursor)} disabled={loading}>
          {loading ? t("common.loading") : t("common.loadMore")}
        </button>
      )}
    </section>
  );
}
