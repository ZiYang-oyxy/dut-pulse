import { render, screen } from "@testing-library/react";
import type { HostKpi } from "../types";
import { KpiGrid } from "./KpiGrid";

function kpi(overrides: Partial<HostKpi> = {}): HostKpi {
  return {
    load_ratio: 0.5,
    load_5m: 1.2,
    nproc: 8,
    active_users: 3,
    min_idle_sec: 60,
    disk_root_pct: 42,
    disk_root_free_gb: 120,
    cpu_busy_pct: 20,
    mem_used_pct: 35,
    users_7d: 5,
    logins_7d: 12,
    ...overrides,
  };
}

describe("KpiGrid", () => {
  it("renders cards with testids (no LOAD card)", () => {
    render(<KpiGrid kpi={kpi()} />);
    expect(screen.getByTestId("kpi-cpu")).toBeInTheDocument();
    expect(screen.getByTestId("kpi-mem")).toBeInTheDocument();
    expect(screen.getByTestId("kpi-disk")).toBeInTheDocument();
    expect(screen.getByTestId("kpi-users")).toBeInTheDocument();
    expect(screen.getByTestId("kpi-logins")).toBeInTheDocument();
    expect(screen.queryByTestId("kpi-load")).not.toBeInTheDocument();
  });

  it("shows CPU busy / MEM / DISK as plain percentages", () => {
    render(<KpiGrid kpi={kpi({ cpu_busy_pct: 20, mem_used_pct: 35, disk_root_pct: 42 })} />);
    expect(screen.getByTestId("kpi-cpu").textContent).toContain("20%");
    expect(screen.getByTestId("kpi-mem").textContent).toContain("35%");
    expect(screen.getByTestId("kpi-disk").textContent).toContain("42%");
  });

  it("does NOT inflate small percentages (≤1)", () => {
    // 回归:cpu 0.2% / mem 0.4% / disk 1% 不得被放大 100 倍
    render(<KpiGrid kpi={kpi({ cpu_busy_pct: 0.2, mem_used_pct: 0.4, disk_root_pct: 1 })} />);
    expect(screen.getByTestId("kpi-cpu").textContent).toContain("0%");
    expect(screen.getByTestId("kpi-mem").textContent).toContain("0%");
    expect(screen.getByTestId("kpi-disk").textContent).toContain("1%");
    expect(screen.getByTestId("kpi-cpu").textContent).not.toContain("20%");
  });

  it("CPU/MEM/DISK fall back to em-dash when null", () => {
    render(<KpiGrid kpi={kpi({ cpu_busy_pct: null, mem_used_pct: null, disk_root_pct: null })} />);
    expect(screen.getByTestId("kpi-cpu").textContent).toContain("—");
    expect(screen.getByTestId("kpi-mem").textContent).toContain("—");
    expect(screen.getByTestId("kpi-disk").textContent).toContain("—");
  });

  it("LOGINS card label tracks the active window", () => {
    const { rerender } = render(<KpiGrid kpi={kpi()} window="24h" />);
    expect(screen.getByTestId("kpi-logins").textContent).toContain("24H LOGINS");
    rerender(<KpiGrid kpi={kpi()} window="7d" />);
    expect(screen.getByTestId("kpi-logins").textContent).toContain("7D LOGINS");
    rerender(<KpiGrid kpi={kpi()} window="30d" />);
    expect(screen.getByTestId("kpi-logins").textContent).toContain("30D LOGINS");
  });

  it("LOGINS label defaults to 7D when window omitted", () => {
    render(<KpiGrid kpi={kpi()} />);
    expect(screen.getByTestId("kpi-logins").textContent).toContain("7D LOGINS");
  });

  describe("threshold tinting (P1-6)", () => {
    it("low values stay ok (no tint)", () => {
      render(<KpiGrid kpi={kpi({ cpu_busy_pct: 10, mem_used_pct: 30, disk_root_pct: 40 })} />);
      expect(screen.getByTestId("kpi-cpu")).toHaveAttribute("data-level", "ok");
      expect(screen.getByTestId("kpi-mem")).toHaveAttribute("data-level", "ok");
      expect(screen.getByTestId("kpi-disk")).toHaveAttribute("data-level", "ok");
    });

    it("warn band lights up correctly per dim", () => {
      // CPU warn 70-90, MEM warn 80-92, DISK warn 80-90
      render(<KpiGrid kpi={kpi({ cpu_busy_pct: 75, mem_used_pct: 85, disk_root_pct: 86 })} />);
      expect(screen.getByTestId("kpi-cpu")).toHaveAttribute("data-level", "warn");
      expect(screen.getByTestId("kpi-mem")).toHaveAttribute("data-level", "warn");
      expect(screen.getByTestId("kpi-disk")).toHaveAttribute("data-level", "warn");
    });

    it("danger band lights up correctly per dim", () => {
      // 报告里 host-06 disk=97 应触发 danger
      render(<KpiGrid kpi={kpi({ cpu_busy_pct: 95, mem_used_pct: 95, disk_root_pct: 97 })} />);
      expect(screen.getByTestId("kpi-cpu")).toHaveAttribute("data-level", "danger");
      expect(screen.getByTestId("kpi-mem")).toHaveAttribute("data-level", "danger");
      expect(screen.getByTestId("kpi-disk")).toHaveAttribute("data-level", "danger");
    });

    it("DISK 偏严:disk=85 触发 warn,mem=85 也是 warn,但 mem=92 跨 danger 而 disk=92 已跨 danger", () => {
      // disk warn=80 danger=90;mem warn=80 danger=92
      render(<KpiGrid kpi={kpi({ disk_root_pct: 91, mem_used_pct: 91 })} />);
      expect(screen.getByTestId("kpi-disk")).toHaveAttribute("data-level", "danger");
      expect(screen.getByTestId("kpi-mem")).toHaveAttribute("data-level", "warn");
    });

    it("null values stay ok (no noisy tint on UNREACH)", () => {
      render(<KpiGrid kpi={kpi({ cpu_busy_pct: null, mem_used_pct: null, disk_root_pct: null })} />);
      expect(screen.getByTestId("kpi-cpu")).toHaveAttribute("data-level", "ok");
      expect(screen.getByTestId("kpi-mem")).toHaveAttribute("data-level", "ok");
      expect(screen.getByTestId("kpi-disk")).toHaveAttribute("data-level", "ok");
    });
  });
});
