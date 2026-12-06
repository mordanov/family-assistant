import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { detectLang, I18nProvider } from "./i18n";
import { apiError, mockFetch } from "./test/fetchMock";

function setNavigatorLanguage(value: string) {
  vi.spyOn(navigator, "language", "get").mockReturnValue(value);
}

describe("i18n", () => {
  afterEach(() => vi.restoreAllMocks());

  it("defaults to Russian for ru* browsers and English otherwise", () => {
    setNavigatorLanguage("ru-RU");
    expect(detectLang()).toBe("ru");
    setNavigatorLanguage("de-DE");
    expect(detectLang()).toBe("en");
  });

  it("prefers the stored language over the browser language", () => {
    setNavigatorLanguage("en-US");
    localStorage.setItem("miveralta-admin-lang", "ru");
    expect(detectLang()).toBe("ru");
  });

  it("switches language on the login screen and persists the choice", async () => {
    setNavigatorLanguage("en-US");
    mockFetch({ "GET /api/v1/admin/auth/me": apiError(401, "unauthorized") });
    render(
      <I18nProvider>
        <App />
      </I18nProvider>,
    );

    expect(await screen.findByRole("heading", { name: "Administrator sign in" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "RU" }));

    expect(screen.getByRole("heading", { name: "Вход администратора" })).toBeInTheDocument();
    expect(localStorage.getItem("miveralta-admin-lang")).toBe("ru");
    expect(document.documentElement.lang).toBe("ru");
  });
});
