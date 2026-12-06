import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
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
