import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { I18nProvider } from "../i18n";
import { apiError, ME, mockFetch } from "../test/fetchMock";

function renderApp() {
  render(
    <I18nProvider>
      <App />
    </I18nProvider>,
  );
}

async function submitLogin() {
  await userEvent.type(await screen.findByLabelText("Username"), "admin");
  await userEvent.type(screen.getByLabelText("Password"), "wrong");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("Login", () => {
  beforeEach(() => localStorage.setItem("miveralta-admin-lang", "en"));
  afterEach(() => vi.unstubAllEnvs());

  it("shows a download link and accessible QR code when an Android APK is configured", async () => {
    vi.stubEnv("VITE_ANDROID_APP_DOWNLOAD_PATH", "/admin/miveralta-assistant.apk");
    mockFetch({ "GET /api/v1/admin/auth/me": apiError(401, "unauthorized") });
    renderApp();

    expect(await screen.findByRole("link", { name: "Download the Android app" })).toHaveAttribute(
      "href",
      new URL("/admin/miveralta-assistant.apk", window.location.origin).href,
    );
    expect(
      screen.getByRole("img", { name: "Scan this QR code to download the Android app" }),
    ).toBeInTheDocument();
  });

  it("does not show an Android download link when no APK is configured", async () => {
    vi.stubEnv("VITE_ANDROID_APP_DOWNLOAD_PATH", "");
    mockFetch({ "GET /api/v1/admin/auth/me": apiError(401, "unauthorized") });
    renderApp();

    await screen.findByRole("button", { name: "Sign in" });
    expect(screen.queryByRole("link", { name: "Download the Android app" })).not.toBeInTheDocument();
  });

  it("translates the Android download controls when switching to Russian", async () => {
    vi.stubEnv("VITE_ANDROID_APP_DOWNLOAD_PATH", "/admin/miveralta-assistant.apk");
    mockFetch({ "GET /api/v1/admin/auth/me": apiError(401, "unauthorized") });
    renderApp();

    await screen.findByRole("link", { name: "Download the Android app" });
    await userEvent.click(screen.getByRole("button", { name: "RU" }));

    expect(await screen.findByRole("link", { name: "Скачать приложение для Android" })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Отсканируйте QR-код, чтобы скачать приложение для Android" }),
    ).toBeInTheDocument();
  });

  it("shows invalid credentials on 401 and stays on the login screen", async () => {
    mockFetch({
      "GET /api/v1/admin/auth/me": apiError(401, "unauthorized"),
      "POST /api/v1/admin/auth/login": apiError(401, "unauthorized"),
    });
    renderApp();
    await submitLogin();

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
    expect(screen.queryByText(/session has expired/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });

  it("maps rate limiting to a friendly message", async () => {
    mockFetch({
      "GET /api/v1/admin/auth/me": apiError(401, "unauthorized"),
      "POST /api/v1/admin/auth/login": apiError(429, "rate_limited"),
    });
    renderApp();
    await submitLogin();

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts");
  });

  it("opens Device Enrollment after a successful login", async () => {
    const { calls } = mockFetch({
      "GET /api/v1/admin/auth/me": apiError(401, "unauthorized"),
      "POST /api/v1/admin/auth/login": { body: ME },
      "GET /api/v1/admin/enrollment/pending": { body: [] },
    });
    renderApp();
    await submitLogin();

    expect(await screen.findByRole("heading", { level: 1, name: "Device Enrollment" })).toBeInTheDocument();
    const login = calls.find((c) => c.url.endsWith("/auth/login"));
    expect(login?.body).toEqual({ username: "admin", password: "wrong" });
  });

  it("returns to login with a notice when the session expires", async () => {
    mockFetch({
      "GET /api/v1/admin/auth/me": { body: ME },
      "GET /api/v1/admin/enrollment/pending": apiError(401, "unauthorized"),
    });
    renderApp();

    expect(await screen.findByText("Your session has expired. Please sign in again.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
