import { api } from "../api";
import { ErrorBanner, useLoad } from "../components/ui";
import { useI18n } from "../i18n";

export function Integrations() {
  const { t, formatDateTime } = useI18n();
  const { data, error, loading, reload } = useLoad(api.integrations);

  return (
    <section>
      <h1>{t("integrations.title")}</h1>
      {error !== null && <ErrorBanner error={error} onRetry={reload} />}
      {loading && !data && <p className="muted">{t("common.loading")}</p>}
      {data && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("integrations.provider")}</th>
                <th>{t("integrations.scope")}</th>
                <th>{t("integrations.status")}</th>
                <th>{t("integrations.account")}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((item) => (
                <tr key={`${item.provider}-${item.scope}`}>
                  <td className="strong">{t(`integrations.provider.${item.provider}`)}</td>
                  <td>{t(`integrations.scope.${item.scope}`)}</td>
                  <td>
                    <span className={`badge ${item.status}`}>{t(`integrations.status.${item.status}`)}</span>
                  </td>
                  <td>
                    {item.account_label ?? "—"}
                    {item.connected_at && <div className="muted">{formatDateTime(item.connected_at)}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
