import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mutateMock = vi.fn();

vi.mock("@/lib/api-client", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api-client")>("@/lib/api-client");
  return { ...actual, apiMutate: (...args: unknown[]) => mutateMock(...args) };
});

import { ApiClientError } from "@/lib/api-client";
import { ContactForm } from "./contact-form";

async function fillRequired(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/full name/i), "Amani Mushi");
  await user.type(screen.getByLabelText(/^email$/i), "amani@example.co.tz");
  await user.type(screen.getByLabelText(/business type/i), "WISP");
  await user.type(screen.getByLabelText(/message/i), "We run 12 hotspot sites in Arusha.");
}

describe("ContactForm", () => {
  beforeEach(() => mutateMock.mockReset());

  it("posts the enquiry to the public contact endpoint and confirms only after success", async () => {
    mutateMock.mockResolvedValue({ success: true, data: { received: true } });
    const user = userEvent.setup();
    render(<ContactForm />);

    await fillRequired(user);
    await user.click(screen.getByRole("button", { name: /send message/i }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/message sent/i));
    expect(mutateMock).toHaveBeenCalledTimes(1);
    const [path, options] = mutateMock.mock.calls[0] as [string, { body: Record<string, string> }];
    expect(path).toBe("/api/v1/public/contact");
    expect(options.body).toMatchObject({
      name: "Amani Mushi",
      email: "amani@example.co.tz",
      business_type: "WISP",
      message: "We run 12 hotspot sites in Arusha.",
      website: "",
    });
  });

  it("shows the API's message when sending fails, never a false success", async () => {
    mutateMock.mockRejectedValue(
      new ApiClientError("We couldn't send your message right now. Please email info@infinitybilling.co.tz directly.", 503),
    );
    const user = userEvent.setup();
    render(<ContactForm />);

    await fillRequired(user);
    await user.click(screen.getByRole("button", { name: /send message/i }));

    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/couldn't send/i));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("does not leak raw technical errors to visitors", async () => {
    mutateMock.mockRejectedValue(new ApiClientError("Request to /api/v1/public/contact failed with 500", 500));
    const user = userEvent.setup();
    render(<ContactForm />);

    await fillRequired(user);
    await user.click(screen.getByRole("button", { name: /send message/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent(/failed with 500/);
    expect(alert).toHaveTextContent(/info@infinitybilling\.co\.tz/);
  });
});
