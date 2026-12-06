import { useCallback, useEffect, useState } from "react";
import { api, ApiError, setCsrfToken, setUnauthorizedHandler, type AdminMe } from "./api";
import { ErrorBanner } from "./components/ui";
import { LanguageSwitcher, useI18n, type MessageKey } from "./i18n";
import { Audit } from "./pages/Audit";
import { Devices } from "./pages/Devices";
import { Enrollment } from "./pages/Enrollment";
import { Integrations } from "./pages/Integrations";
import { Login } from "./pages/Login";
import { Members } from "./pages/Members";

type PageKey = "enrollment" | "members" | "devices" | "integrations" | "audit";

const NAV: { key: PageKey; label: MessageKey }[] = [
  { key: "enrollment", label: "nav.enrollment" },
  { key: "members", label: "nav.members" },
  { key: "devices", label: "nav.devices" },
  { key: "integrations", label: "nav.integrations" },
  { key: "audit", label: "nav.audit" },
];

type Auth = { state: "checking" } | { state: "failed"; error: unknown } | { state: "anonymous" } | { state: "signed-in"; me: AdminMe };

export function App() {
  const { t } = useI18n();
  const [auth, setAuth] = useState<Auth>({ state: "checking" });
  const [sessionExpired, setSessionExpired] = useState(false);

  const signIn = useCallback((me: AdminMe) => {
    setCsrfToken(me.csrf_token);
    setSessionExpired(false);
    setAuth({ state: "signed-in", me });
  }, []);

  const checkSession = useCallback(async () => {
    setAuth({ state: "checking" });
    try {
      signIn(await api.me());
    } catch (err) {
      setAuth(err instanceof ApiError && err.status === 401 ? { state: "anonymous" } : { state: "failed", error: err });
    }
  }, [signIn]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setCsrfToken(null);
      setSessionExpired(true);
      setAuth({ state: "anonymous" });
    });
    void checkSession();
    return () => setUnauthorizedHandler(null);
  }, [checkSession]);

  async function logout() {
    try {
      await api.logout();
    } catch {
      // The session is dropped locally either way.
    }
    setCsrfToken(null);
    setSessionExpired(false);
    setAuth({ state: "anonymous" });
  }

  switch (auth.state) {
    case "checking":
      return (
        <div className="login-page">
          <div className="login-top">
            <LanguageSwitcher />
          </div>
          <p className="muted center">{t("common.loading")}</p>
        </div>
      );
    case "failed":
      return (
        <div className="login-page">
          <div className="login-top">
            <LanguageSwitcher />
          </div>
          <div className="card login-card">
            <ErrorBanner error={auth.error} onRetry={checkSession} />
          </div>
        </div>
      );
    case "anonymous":
      return <Login onLoggedIn={signIn} sessionExpired={sessionExpired} />;
    case "signed-in":
      return <Shell me={auth.me} onLogout={logout} />;
  }
}

function Shell({ me, onLogout }: { me: AdminMe; onLogout: () => void }) {
  const { t } = useI18n();
  const [page, setPage] = useState<PageKey>("enrollment");
  const [deviceUser, setDeviceUser] = useState<string | null>(null);

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Main">
        <div className="brand">{t("app.title")}</div>
        <ul>
          {NAV.map((item) => (
            <li key={item.key}>
              <button
                type="button"
                className={page === item.key ? "nav-item active" : "nav-item"}
                aria-current={page === item.key ? "page" : undefined}
                onClick={() => {
                  setPage(item.key);
                  if (item.key === "devices") setDeviceUser(null);
                }}
              >
                {t(item.label)}
              </button>
            </li>
          ))}
        </ul>
        <div className="sidebar-footer">
          <LanguageSwitcher />
          <div className="muted small-text">{t("nav.signedInAs", { name: me.username })}</div>
          <button type="button" onClick={onLogout}>
            {t("nav.logout")}
          </button>
        </div>
      </nav>
      <main className="content">
        {page === "enrollment" && <Enrollment />}
        {page === "members" && (
          <Members
            onShowDevices={(userId) => {
              setDeviceUser(userId);
              setPage("devices");
            }}
          />
        )}
        {page === "devices" && <Devices userId={deviceUser} onUserChange={setDeviceUser} />}
        {page === "integrations" && <Integrations />}
        {page === "audit" && <Audit />}
      </main>
    </div>
  );
}
