import { fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse, server } from "../test/msw-server";
import { renderWithProviders } from "../test/render";
import { SettingsForm } from "./SettingsForm";

const DEFAULT_SETTINGS = {
  load_busy_thr: 0.5,
  active_idle_min: 30,
  stale_days: 7,
  sample_interval_sec: 60,
  ssh_timeout_sec: 8,
  ssh_concurrency: 16,
  retention_days: 90,
  raw_excerpt_keep_hours: 24,
  webhook_url: null,
};

test("shows skeleton while loading then renders chinese labels", async () => {
  server.use(
    http.get("/api/settings", async () => {
      await new Promise((r) => setTimeout(r, 0));
      return HttpResponse.json(DEFAULT_SETTINGS);
    }),
  );
  renderWithProviders(<SettingsForm />);
  expect(screen.getByTestId("settings-skeleton")).toBeInTheDocument();
  await waitFor(() => {
    expect(screen.getByText("占用 负载阈值")).toBeInTheDocument();
  });
});

test("loads and renders 8 number inputs + webhook_url", async () => {
  server.use(http.get("/api/settings", () => HttpResponse.json(DEFAULT_SETTINGS)));
  renderWithProviders(<SettingsForm />);
  await waitFor(() => {
    expect((screen.getByTestId("setting-stale_days") as HTMLInputElement).value).toBe("7");
    expect((screen.getByTestId("setting-load_busy_thr") as HTMLInputElement).value).toBe("0.5");
    expect((screen.getByTestId("setting-webhook_url") as HTMLInputElement).value).toBe("");
  });
});

test("PATCH on blur with new value", async () => {
  let received: unknown = null;
  server.use(
    http.get("/api/settings", () => HttpResponse.json(DEFAULT_SETTINGS)),
    http.patch("/api/settings", async ({ request }) => {
      received = await request.json();
      return HttpResponse.json({ ...DEFAULT_SETTINGS, stale_days: 14 });
    }),
  );
  renderWithProviders(<SettingsForm />);
  const input = await screen.findByTestId("setting-stale_days") as HTMLInputElement;
  fireEvent.change(input, { target: { value: "14" } });
  fireEvent.blur(input);
  await waitFor(() => expect(received).toEqual({ stale_days: 14 }));
});

test("commits onBlur and shows success toast", async () => {
  server.use(
    http.get("/api/settings", () => HttpResponse.json(DEFAULT_SETTINGS)),
    http.patch("/api/settings", async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({ ...DEFAULT_SETTINGS, ...body });
    }),
  );
  renderWithProviders(<SettingsForm />);
  await screen.findByTestId("setting-load_busy_thr");
  const input = screen.getByTestId("setting-load_busy_thr") as HTMLInputElement;
  fireEvent.change(input, { target: { value: "2" } });
  fireEvent.blur(input);
  await waitFor(() => {
    expect(screen.getByTestId("settings-saved")).toHaveTextContent(/已保存/);
  });
});

test("422 from server shows error toast", async () => {
  server.use(
    http.get("/api/settings", () => HttpResponse.json(DEFAULT_SETTINGS)),
    http.patch("/api/settings", () =>
      HttpResponse.json({ error: "unknown settings keys: ['x']", trace_id: "x" }, { status: 422 })),
  );
  renderWithProviders(<SettingsForm />);
  const input = await screen.findByTestId("setting-stale_days") as HTMLInputElement;
  fireEvent.change(input, { target: { value: "99" } });
  fireEvent.blur(input);
  await waitFor(() => {
    expect(screen.getByRole("status")).toHaveTextContent(/保存失败/);
  });
});

test("empty webhook string is sent as null", async () => {
  let received: unknown = null;
  server.use(
    http.get("/api/settings", () => HttpResponse.json({ ...DEFAULT_SETTINGS, webhook_url: "https://old" })),
    http.patch("/api/settings", async ({ request }) => {
      received = await request.json();
      return HttpResponse.json({ ...DEFAULT_SETTINGS, webhook_url: null });
    }),
  );
  renderWithProviders(<SettingsForm />);
  const input = await screen.findByTestId("setting-webhook_url") as HTMLInputElement;
  fireEvent.change(input, { target: { value: "" } });
  fireEvent.blur(input);
  await waitFor(() => expect(received).toEqual({ webhook_url: null }));
});

test("does not PATCH when value unchanged on blur", async () => {
  let count = 0;
  server.use(
    http.get("/api/settings", () => HttpResponse.json(DEFAULT_SETTINGS)),
    http.patch("/api/settings", () => {
      count++;
      return HttpResponse.json(DEFAULT_SETTINGS);
    }),
  );
  renderWithProviders(<SettingsForm />);
  const input = await screen.findByTestId("setting-stale_days") as HTMLInputElement;
  fireEvent.blur(input);
  await new Promise((r) => setTimeout(r, 50));
  expect(count).toBe(0);
});
