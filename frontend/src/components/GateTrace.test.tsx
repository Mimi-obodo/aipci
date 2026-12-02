import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { GateTrace } from "./GateTrace";
import type { GateResult } from "../api";

const refusedGates: GateResult[] = [
  {
    gate: "Gate 1 - Schema",
    outcome: "PASS",
    reason: "ProcessorOutput satisfied the structural schema.",
  },
  {
    gate: "Gate 2 - Citation",
    outcome: "FAIL",
    reason: "Citation 'nl.absent' does not resolve to any rule in the retrieved table.",
  },
  {
    gate: "Gate 3 - Confidence",
    outcome: "NOT_REACHED",
    reason: "Not reached: Gate 2 failed.",
  },
  {
    gate: "Gate 4 - Human Authority",
    outcome: "NOT_REACHED",
    reason: "Not reached: Gate 2 failed.",
  },
];

describe("GateTrace", () => {
  it("shows exactly where a refused case stopped", () => {
    const { container } = render(
      <GateTrace
        gateResults={refusedGates}
        confidenceThreshold={0.85}
        disposition="REFUSED"
      />,
    );

    expect(screen.getByTestId("stopped-at").textContent).toContain(
      "Gate 2 - Citation",
    );
    expect(screen.getByTestId("disposition").textContent).toContain("REFUSED");

    const failed = container.querySelectorAll('[data-outcome="FAIL"]');
    expect(failed).toHaveLength(1);
    expect(failed[0].getAttribute("data-gate")).toBe("Gate 2 - Citation");

    const notReached = container.querySelectorAll(
      '[data-outcome="NOT_REACHED"]',
    );
    expect(notReached).toHaveLength(2);
    expect(container.textContent).toContain("NOT REACHED");
    expect(
      container.querySelectorAll(".gate-not-reached"),
    ).toHaveLength(2);
  });

  it("shows an analyser halt without a failing gate", () => {
    const gates: GateResult[] = [
      {
        gate: "Gate 1 - Schema",
        outcome: "PASS",
        reason: "Analyser output satisfied the structural schema.",
      },
      {
        gate: "Gate 2 - Citation",
        outcome: "NOT_REACHED",
        reason: "Not reached: pipeline halted at analyser.",
      },
      {
        gate: "Gate 3 - Confidence",
        outcome: "NOT_REACHED",
        reason: "Not reached: pipeline halted at analyser.",
      },
      {
        gate: "Gate 4 - Human Authority",
        outcome: "NOT_REACHED",
        reason: "Not reached: pipeline halted at analyser.",
      },
    ];
    render(
      <GateTrace
        gateResults={gates}
        confidenceThreshold={0.85}
        disposition="AWAITING_HUMAN_REVIEW"
        terminateReason="Worker classification is INDETERMINATE."
      />,
    );
    expect(screen.getByTestId("stopped-at").textContent).toContain("Analyser");
    expect(screen.getByRole("alert").textContent).toContain("INDETERMINATE");
  });

  it("shows the confidence against the threshold in force", () => {
    const gates: GateResult[] = [
      {
        gate: "Gate 1 - Schema",
        outcome: "PASS",
        reason: "ok",
      },
      {
        gate: "Gate 2 - Citation",
        outcome: "PASS",
        reason: "ok",
      },
      {
        gate: "Gate 3 - Confidence",
        outcome: "FAIL",
        reason: "Lowest determination confidence 0.62 is below threshold 0.85.",
        observed: 0.62,
        threshold: 0.85,
      },
      {
        gate: "Gate 4 - Human Authority",
        outcome: "FAIL",
        reason: "Human authority required.",
      },
    ];
    const { container } = render(
      <GateTrace
        gateResults={gates}
        confidenceThreshold={0.85}
        disposition="AWAITING_HUMAN_REVIEW"
      />,
    );
    expect(container.textContent).toContain("0.62");
    expect(container.textContent).toContain("0.85");
    expect(container.querySelector(".meter-fail")).not.toBeNull();
  });
});
