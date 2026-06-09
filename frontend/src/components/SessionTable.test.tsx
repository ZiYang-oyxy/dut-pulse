import { fireEvent, screen } from "@testing-library/react";
import { renderWithProviders } from "../test/render";
import { SessionTable } from "./SessionTable";

test("empty state shows No sessions", () => {
  renderWithProviders(<SessionTable sessions={[]} />);
  expect(screen.getByText("暂无登录记录")).toBeInTheDocument();
});

test("renders one row per session and marks alive", () => {
  renderWithProviders(<SessionTable sessions={[
    { user: "alice", from_ip: "1.1.1.1", login_ts: 1700000000, logout_ts: null, duration_sec: 60, alive: true },
    { user: "bob", from_ip: "2.2.2.2", login_ts: 1699999000, logout_ts: 1699999300, duration_sec: 300, alive: false },
  ]} />);
  expect(screen.getByTestId("session-row-0")).toHaveAttribute("data-alive", "true");
  expect(screen.getByTestId("session-row-1")).toHaveAttribute("data-alive", "false");
  expect(screen.getByText("alice")).toBeInTheDocument();
  expect(screen.getByText("bob")).toBeInTheDocument();
});

test("groups sessions sharing (user,ip) under a fold row", () => {
  renderWithProviders(<SessionTable sessions={[
    { user: "alice", from_ip: "192.0.2.1", login_ts: 1700000000, logout_ts: 1700000060, duration_sec: 60, alive: false },
    { user: "alice", from_ip: "192.0.2.1", login_ts: 1699990000, logout_ts: 1699993600, duration_sec: 3600, alive: false },
    { user: "alice", from_ip: "192.0.2.1", login_ts: 1699980000, logout_ts: 1699983600, duration_sec: 3600, alive: false },
  ]} />);
  const fold = screen.getByTestId("session-fold-alice|192.0.2.1");
  expect(fold).toHaveAttribute("data-expanded", "false");
  // expand
  fireEvent.click(fold);
  expect(screen.getByTestId("session-fold-alice|192.0.2.1")).toHaveAttribute("data-expanded", "true");
});

test("collapsed session group still exposes a visible summary row", () => {
  renderWithProviders(<SessionTable sessions={[
    { user: "root", from_ip: "192.0.2.39", login_ts: 1700000000, logout_ts: 1700000060, duration_sec: 60, alive: false },
    { user: "root", from_ip: "192.0.2.39", login_ts: 1699990000, logout_ts: 1699993600, duration_sec: 3600, alive: false },
  ]} />);
  const fold = screen.getByTestId("session-fold-root|192.0.2.39");
  expect(fold).toHaveAttribute("data-expanded", "false");
  expect(fold).toHaveTextContent("root");
  expect(fold).toHaveTextContent("192.0.2.39");
  expect(fold).toHaveTextContent("×2");
  expect(fold).toHaveTextContent("─ closed");
});

test("groups containing LIVE sessions are auto-expanded so live rows are visible", () => {
  renderWithProviders(<SessionTable sessions={[
    { user: "root", from_ip: "192.0.2.39", login_ts: 1700000000, logout_ts: null, duration_sec: 60, alive: true },
    { user: "root", from_ip: "192.0.2.39", login_ts: 1699990000, logout_ts: null, duration_sec: 3600, alive: true },
  ]} />);
  const fold = screen.getByTestId("session-fold-root|192.0.2.39");
  expect(fold).toHaveAttribute("data-expanded", "true");
  // fold 行汇总 + 2 条明细行都在 DOM 中
  expect(fold).toHaveTextContent("live ×2");
  // 折叠组以第一条作汇总行(fold),展开后追加剩余 1 条明细
  expect(screen.getByTestId("session-row-1")).toHaveAttribute("data-alive", "true");
});

test("does NOT collapse different users on the same IP (P1-5 regression)", () => {
  renderWithProviders(<SessionTable sessions={[
    { user: "carol", from_ip: "198.51.100.20", login_ts: 1700000000, logout_ts: null, duration_sec: 60, alive: true },
    { user: "bob",   from_ip: "198.51.100.20", login_ts: 1699990000, logout_ts: null, duration_sec: 60, alive: true },
    { user: "alice", from_ip: "198.51.100.20", login_ts: 1699980000, logout_ts: 1699983600, duration_sec: 3600, alive: false },
    { user: "dave",  from_ip: "198.51.100.20", login_ts: 1699970000, logout_ts: 1699973600, duration_sec: 3600, alive: false },
  ]} />);
  // 4 个不同用户共享同 IP,旧行为只暴露 carol;现在每个用户独立成行
  expect(screen.getByText("carol")).toBeInTheDocument();
  expect(screen.getByText("bob")).toBeInTheDocument();
  expect(screen.getByText("alice")).toBeInTheDocument();
  expect(screen.getByText("dave")).toBeInTheDocument();
  // 单条会话不应进入 fold 行
  expect(screen.queryByTestId("session-fold-carol|198.51.100.20")).toBeNull();
  expect(screen.queryByTestId("session-fold-bob|198.51.100.20")).toBeNull();
});

test("duration mini-bar threshold reflects 4h/8h cutoffs", () => {
  renderWithProviders(<SessionTable sessions={[
    { user: "u1", from_ip: "1.1.1.1", login_ts: 1, logout_ts: 2, duration_sec: 60, alive: false },          // ok
    { user: "u2", from_ip: "2.2.2.2", login_ts: 1, logout_ts: 2, duration_sec: 5 * 3600, alive: false },     // warn (>4h)
    { user: "u3", from_ip: "3.3.3.3", login_ts: 1, logout_ts: 2, duration_sec: 9 * 3600, alive: false },     // danger (>8h)
  ]} />);
  expect(screen.getByTestId("session-duration-bar-0")).toHaveAttribute("data-threshold", "ok");
  expect(screen.getByTestId("session-duration-bar-1")).toHaveAttribute("data-threshold", "warn");
  expect(screen.getByTestId("session-duration-bar-2")).toHaveAttribute("data-threshold", "danger");
});
