import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MissionComposer } from "./MissionComposer";

describe("MissionComposer", () => {
  it("validates short descriptions and submits structured input", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<MissionComposer busy={false} geminiConfigured={true} onSubmit={onSubmit} />);

    const textarea = screen.getByLabelText(/what should your ai civilization accomplish/i);
    fireEvent.change(textarea, { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: /create mission/i }));
    expect(await screen.findByText(/at least 5 characters/i)).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();

    fireEvent.change(textarea, { target: { value: "Solve x**2 - 9 = 0" } });
    fireEvent.click(screen.getByRole("button", { name: /create mission/i }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ description: "Solve x**2 - 9 = 0", risk_level: "high" }),
    );
  });
});
