import { fireEvent, screen } from "@testing-library/react";
import { renderWithProviders } from "../test/render";
import { StateTimeline } from "./StateTimeline";

test("renders empty placeholder when no segments", () => {
  renderWithProviders(<StateTimeline segments={[]} />);
  expect(screen.getByTestId("timeline-empty")).toBeInTheDocument();
});

test("renders one rect per segment with state attr", () => {
  renderWithProviders(<StateTimeline segments={[
    { ts: 1000, state: "FREE", duration_sec: 600 },
    { ts: 1600, state: "BUSY", duration_sec: 300 },
  ]} />);
  const s0 = screen.getByTestId("timeline-seg-0");
  const s1 = screen.getByTestId("timeline-seg-1");
  expect(s0).toHaveAttribute("data-state", "FREE");
  expect(s1).toHaveAttribute("data-state", "BUSY");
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

test("hover reveals cursor + tooltip", () => {
  renderWithProviders(
    <StateTimeline
      segments={[
        { ts: 1000, state: "FREE", duration_sec: 600 },
        { ts: 1600, state: "BUSY", duration_sec: 300 },
      ]}
    />,
  );
  const tl = screen.getByTestId("state-timeline");
  const svg = tl.querySelector("svg")!;
  // jsdom getBoundingClientRect returns zeros — tooltip path still mounts via state
  fireEvent.mouseMove(svg, { clientX: 50, clientY: 30 });
  expect(screen.getByTestId("timeline-cursor")).toBeInTheDocument();
  expect(screen.getByTestId("timeline-tooltip")).toBeInTheDocument();
});
