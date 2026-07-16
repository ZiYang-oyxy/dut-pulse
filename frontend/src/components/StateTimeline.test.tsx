import { fireEvent, screen, within } from "@testing-library/react";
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

// 总跨度 = 历史 + 未来(等长) = 2 × count × bucket_sec。24h → 48 桶宽。
const TOTAL_UNITS = 48;

test("renders reservation as the first track with centered label", () => {
  const buckets = makeBuckets();
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[
        {
          start_ts: buckets.start_ts + 3600,
          end_ts: buckets.start_ts + 10800,
          label: "alice",
          detail: "project-a",
        },
      ]}
    />,
  );

  const tracks = screen.getByTestId("timeline-tracks");
  expect(tracks.firstElementChild).toBe(screen.getByTestId("timeline-reservation-row"));
  expect(screen.getByTestId("timeline-reservation-0")).toHaveTextContent("alice");
  // 历史预约落在左半:start+3600 → left = (1/48)*100
  expect(screen.getByTestId("timeline-reservation-0")).toHaveStyle({
    left: `${(1 / TOTAL_UNITS) * 100}%`,
    width: `${(2 / TOTAL_UNITS) * 100}%`,
  });
});

test("future reservations render on the right half of the unified track", () => {
  const buckets = makeBuckets();
  const now = buckets.start_ts + buckets.count * buckets.bucket_sec;
  const futureEnd = now + buckets.count * buckets.bucket_sec; // 未来段末尾
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[
        // 未来预约:now + 6h ~ now + 12h → 落在右半 (50%,...)
        { start_ts: now + 6 * 3600, end_ts: now + 12 * 3600, label: "future", detail: "next" },
        // 完全超出未来段(> futureEnd)→ 不可见
        { start_ts: futureEnd + 3600, end_ts: futureEnd + 7200, label: "outside", detail: "later" },
      ]}
    />,
  );

  const track = within(screen.getByTestId("timeline-reservation-row"));
  expect(track.getByText("future")).toBeInTheDocument();
  // now+6h → left = 50 + (6/48)*100
  expect(screen.getByTestId("timeline-reservation-0")).toHaveStyle({
    left: `${50 + (6 / TOTAL_UNITS) * 100}%`,
  });
  expect(track.queryByText("outside")).not.toBeInTheDocument();
});

test("clips reservations to the full span and ignores invisible ranges", () => {
  const buckets = makeBuckets();
  const futureEnd =
    buckets.start_ts + 2 * buckets.count * buckets.bucket_sec; // 历史+未来末尾
  renderWithProviders(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[
        {
          start_ts: buckets.start_ts - 3600, // 越过左边界 → 裁到 0%
          end_ts: buckets.start_ts + 7200,
          label: "alice",
          detail: "project-a",
        },
        {
          start_ts: futureEnd + 1, // 越过右边界 → 不可见
          end_ts: futureEnd + 3600,
          label: "outside",
          detail: "project-b",
        },
        {
          start_ts: buckets.start_ts + 100,
          end_ts: buckets.start_ts + 100, // 零长 → 忽略
          label: "invalid",
          detail: "project-c",
        },
      ]}
    />,
  );

  expect(screen.getByTestId("timeline-reservation-0")).toHaveStyle({
    left: "0%",
    width: `${(2 / TOTAL_UNITS) * 100}%`,
  });
  const track = within(screen.getByTestId("timeline-reservation-row"));
  expect(track.queryByText("outside")).not.toBeInTheDocument();
  expect(track.queryByText("invalid")).not.toBeInTheDocument();
});

test("shows reservation details on hover and omits an empty reservation track", () => {
  const buckets = makeBuckets();
  const { rerender } = renderWithProviders(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[
        {
          start_ts: buckets.start_ts + 3600,
          end_ts: buckets.start_ts + 7200,
          label: "alice",
          detail: "project-a",
        },
      ]}
    />,
  );

  fireEvent.mouseEnter(screen.getByTestId("timeline-reservation-0"));
  expect(screen.getByTestId("cell-tooltip")).toHaveTextContent("alice");
  expect(screen.getByTestId("cell-tooltip")).toHaveTextContent("project-a");

  rerender(
    <StateTimeline
      segments={[{ ts: buckets.start_ts, state: "FREE", duration_sec: 86400 }]}
      buckets={buckets}
      window="24h"
      overlayEntries={[]}
    />,
  );
  expect(screen.queryByTestId("timeline-reservation-row")).not.toBeInTheDocument();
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
