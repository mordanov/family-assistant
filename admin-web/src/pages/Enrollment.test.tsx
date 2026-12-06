import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import type { MemberAdminView, PendingEnrollment } from "../api";
import { App } from "../App";
import { I18nProvider } from "../i18n";
import { apiError, ME, mockFetch } from "../test/fetchMock";

const REQUEST: PendingEnrollment = {
  request_id: "req-42",
  display_name: "Masha",
  device: { name: "Pixel 8", platform: "android", os_version: "14", app_version: "1.0.0" },
  created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  expires_at: new Date(Date.now() + 10 * 60_000).toISOString(),
};

const MEMBER = (id: string, name: string, status: "active" | "disabled" = "active"): MemberAdminView => ({
  id,
  display_name: name,
  status,
  created_at: "2026-01-01T00:00:00Z",
  active_device_count: 1,
});

const DEVICE = {
  id: "d1",
  user_id: "u-new",
  name: "Pixel 8",
  platform: "android",
  app_version: "1.0.0",
  enrolled_at: "2026-01-01T00:00:00Z",
  last_seen_at: null,
  status: "active",
};

function setup(extra: Parameters<typeof mockFetch>[0] = {}) {
  const mock = mockFetch({
    "GET /api/v1/admin/auth/me": { body: ME },
    "GET /api/v1/admin/enrollment/pending": { body: [REQUEST] },
    "GET /api/v1/admin/users": {
      body: { items: [MEMBER("u1", "Alex"), MEMBER("u2", "Gone", "disabled")], next_cursor: null },
    },
    "POST /api/v1/admin/enrollment/lookup-by-code": { body: REQUEST },
    ...extra,
  });
  render(
    <I18nProvider>
      <App />
    </I18nProvider>,
  );
  return mock;
}

async function lookUp(typed = "123456789012") {
  const input = await screen.findByLabelText("Enrollment code shown on the device");
  await userEvent.type(input, typed);
  await userEvent.click(screen.getByRole("button", { name: "Find request" }));
}

describe("Device Enrollment", () => {
  beforeEach(() => localStorage.setItem("miveralta-admin-lang", "en"));

  it("masks the code and looks it up with the CSRF header", async () => {
    const { calls } = setup();
    const input = await screen.findByLabelText("Enrollment code shown on the device");
    await userEvent.type(input, "1234x5678 9012345");
    expect(input).toHaveValue("1234-5678-9012");

    await userEvent.click(screen.getByRole("button", { name: "Find request" }));
    expect(await screen.findByRole("heading", { name: "Review request" })).toBeInTheDocument();

    const lookup = calls.find((c) => c.url.endsWith("/lookup-by-code"));
    expect(lookup?.body).toEqual({ code: "1234-5678-9012" });
    expect(lookup?.headers["X-CSRF-Token"]).toBe("csrf-123");
    const card = screen.getByRole("region", { name: "Review request" });
    expect(within(card).getByText("Pixel 8")).toBeInTheDocument();
    expect(within(card).getByText(/5 minutes ago/)).toBeInTheDocument();
  });

  it("approves as a new member only after explicit confirmation", async () => {
    const { calls } = setup({
      "POST /api/v1/admin/enrollment/approve-by-code": {
        body: { request_id: REQUEST.request_id, member: MEMBER("u-new", "Maria"), device: DEVICE },
      },
    });
    await lookUp();

    const name = await screen.findByLabelText("Member name");
    expect(name).toHaveValue("Masha");
    await userEvent.clear(name);
    await userEvent.type(name, "Maria");
    await userEvent.click(screen.getByRole("button", { name: "Approve…" }));

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Create member “Maria”");
    expect(calls.some((c) => c.url.endsWith("/approve-by-code"))).toBe(false);
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));

    expect(await screen.findByRole("status")).toHaveTextContent("now belongs to Maria");
    const approve = calls.find((c) => c.url.endsWith("/approve-by-code"));
    expect(approve?.method).toBe("POST");
    expect(approve?.headers["X-CSRF-Token"]).toBe("csrf-123");
    expect(approve?.body).toEqual({
      code: "1234-5678-9012",
      request_id: "req-42",
      decision: { type: "create_member", display_name: "Maria" },
    });
  });

  it("attaches the device to an existing active member", async () => {
    const { calls } = setup({
      "POST /api/v1/admin/enrollment/approve-by-code": {
        body: { request_id: REQUEST.request_id, member: MEMBER("u1", "Alex"), device: DEVICE },
      },
    });
    await lookUp();

    await userEvent.click(screen.getByLabelText("Attach to an existing member"));
    const picker = await screen.findByLabelText("Member");
    expect(within(picker).queryByRole("option", { name: "Gone" })).not.toBeInTheDocument();
    await userEvent.selectOptions(picker, "u1");
    await userEvent.click(screen.getByRole("button", { name: "Approve…" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Approve" }));

    await screen.findByRole("status");
    expect(calls.find((c) => c.url.endsWith("/approve-by-code"))?.body).toMatchObject({
      decision: { type: "attach_device", user_id: "u1" },
    });
  });

  it("rejects the reviewed request after confirmation", async () => {
    const { calls } = setup({
      "POST /api/v1/admin/enrollment/req-42/reject": { status: 204 },
    });
    await lookUp();

    const card = await screen.findByRole("region", { name: "Review request" });
    await userEvent.click(within(card).getByRole("button", { name: "Reject…" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Reject" }));

    expect(await screen.findByRole("status")).toHaveTextContent("The request was rejected.");
    const reject = calls.find((c) => c.url.endsWith("/reject"));
    expect(reject?.headers["X-CSRF-Token"]).toBe("csrf-123");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("explains an unknown or expired code", async () => {
    setup({ "POST /api/v1/admin/enrollment/lookup-by-code": apiError(404, "enrollment_unavailable") });
    await lookUp();

    expect(await screen.findByRole("alert")).toHaveTextContent("No pending request matches this code");
  });

  it("keeps the confirmation open and shows a conflict error", async () => {
    setup({ "POST /api/v1/admin/enrollment/approve-by-code": apiError(409, "conflict") });
    await lookUp();
    await userEvent.click(await screen.findByRole("button", { name: "Approve…" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("conflicts with the current state");
  });
});
