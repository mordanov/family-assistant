import { useState, type FormEvent } from "react";
import { api, ApiError, type AdminMe } from "../api";
import { ErrorBanner } from "../components/ui";
import { LanguageSwitcher, useI18n } from "../i18n";

export function Login({ onLoggedIn, sessionExpired }: { onLoggedIn: (me: AdminMe) => void; sessionExpired: boolean }) {
  const { t } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onLoggedIn(await api.login(username, password));
    } catch (err) {
      setError(err);
      setPassword("");
      setBusy(false);
    }
  }

  const invalid = error instanceof ApiError && error.status === 401;

  return (
    <div className="login-page">
      <div className="login-top">
        <LanguageSwitcher />
      </div>
      <form className="card login-card" onSubmit={submit}>
        <h1>{t("app.title")}</h1>
        <h2>{t("login.title")}</h2>
        {sessionExpired && error === null && <div className="banner info">{t("login.sessionExpired")}</div>}
        {invalid ? (
          <div className="banner error" role="alert">
            {t("login.invalid")}
          </div>
        ) : (
          error !== null && <ErrorBanner error={error} />
        )}
        <label>
          {t("login.username")}
          <input
            name="username"
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            autoFocus
          />
        </label>
        <label>
          {t("login.password")}
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        <button type="submit" className="primary" disabled={busy || !username || !password}>
          {busy ? t("login.submitting") : t("login.submit")}
        </button>
      </form>
    </div>
  );
}
