import { fireEvent, screen } from "@testing-library/react";
import { renderWithProviders } from "../test/render";
import { StateTimeline } from "./StateTimeline";
import type { TimelineBuckets } from "../types";

function makeBuckets(overrides: Partial<TimelineBuckets> = {}): TimelineBuckets {
  const count = 24;
  return {
    count,
    bucket_sec: 3600,
    start_ts: 1_700_000_000,
    login: Array(count).fill(0),
    reboot: Array(count).fill(0),
    login_detail: Array(count)
      .fill(null)
      .map(() => []),
    login_overflow: Array(count).fill(0),
    ...overrides,
  };
}

test("renders empty placeholder when no segments and no buckets", () => {
  renderWithProviders(<StateTimeline segments={[]} />);
  expect(screen.getByTestId("timeline-empty")).toBeInTheDocument();
});

test("renders state band with one rect per segment", () => {
  renderWithProviders(
    <StateTimeline
      segments={[
        { ts: 1000, state: "FREE", duration_sec: 600 },
        { ts: 1600, state: "BUSY", duration_sec: 300 },
      ]}
    />,
  );
  expect(screen.getByTestId("timeline-seg-0")).toHaveAttribute(
    "data-state",
    "FREE",
  );
  expect(screen.getByTestId("timeline-seg-1")).toHaveAttribute(
    "data-state",
    "BUSY",
  );
});

test("renders window selector when window+onChange supplied", () => {
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: 1000, state: "FREE", duration_sec: 600 }]}
      window="7d"
      onWindowChange={() => undefined}
    />,
  );
  expect(screen.getByTestId("timeline-window-24h")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-window-7d")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-window-30d")).toBeInTheDocument();
});

test("renders three rows + axis + NOW marker when buckets present", () => {
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: 1000, state: "FREE", duration_sec: 600 }]}
      buckets={makeBuckets()}
      window="24h"
      onWindowChange={() => undefined}
    />,
  );
  expect(screen.getByTestId("timeline-login-row")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-reboot-row")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-state-band")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-axis")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-now")).toBeInTheDocument();
});

test("hover login cell mounts tooltip with detail and overflow", () => {
  const buckets = makeBuckets();
  buckets.login[3] = 7;
  buckets.login_detail[3] = [
    { user: "alice", login_ts: buckets.start_ts + 3 * 3600 + 60, from_ip: null },
    { user: "bob", login_ts: buckets.start_ts + 3 * 3600 + 120, from_ip: null },
    { user: "alice", login_ts: buckets.start_ts + 3 * 3600 + 180, from_ip: null },
    { user: "carol", login_ts: buckets.start_ts + 3 * 3600 + 240, from_ip: null },
    { user: "dave", login_ts: buckets.start_ts + 3 * 3600 + 300, from_ip: null },
  ];
  buckets.login_overflow[3] = 2;

  renderWithProviders(
    <StateTimeline
      segments={[{ ts: 1000, state: "FREE", duration_sec: 600 }]}
      buckets={buckets}
      window="24h"
    />,
  );
  const cell = screen.getByTestId("timeline-login-row-cell-3");
  fireEvent.mouseOver(cell);
  const tip = screen.getByTestId("cell-tooltip");
  expect(tip).toHaveTextContent("7 次登录");
  expect(tip).toHaveTextContent("alice");
  expect(tip).toHaveTextContent("+2 more");
});

test("hover reboot cell mounts tooltip with reboot count", () => {
  const buckets = makeBuckets();
  buckets.reboot[5] = 1;
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: 1000, state: "FREE", duration_sec: 600 }]}
      buckets={buckets}
      window="24h"
    />,
  );
  const cell = screen.getByTestId("timeline-reboot-row-cell-5");
  fireEvent.mouseOver(cell);
  const tip = screen.getByTestId("cell-tooltip");
  expect(tip).toHaveTextContent("1 次重启");
});

test("graceful degrade: only state band when buckets undefined", () => {
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: 1000, state: "FREE", duration_sec: 600 }]}
    />,
  );
  expect(screen.queryByTestId("timeline-login-row")).not.toBeInTheDocument();
  expect(screen.queryByTestId("timeline-reboot-row")).not.toBeInTheDocument();
  expect(screen.getByTestId("timeline-state-band")).toBeInTheDocument();
});
