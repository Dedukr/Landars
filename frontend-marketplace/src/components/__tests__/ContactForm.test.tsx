import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import ContactForm from "../ContactForm";
import { httpClient } from "@/utils/httpClient";

jest.mock("@/utils/httpClient", () => ({ httpClient: { post: jest.fn() } }));

let mockUser: { first_name?: string; surname?: string; email: string } | null = null;
jest.mock("@/contexts/AuthContext", () => ({
  useAuth: () => ({ user: mockUser, loading: false }),
}));

const post = httpClient.post as jest.Mock;

function type(label: RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

function fillValidForm() {
  type(/full name/i, "Olena Kovalenko");
  type(/email address/i, "Olena@Example.com");
  type(/subject/i, "order");
  type(/^message/i, "Где мой заказ LF-1042?");
}

function send() {
  fireEvent.click(screen.getByRole("button", { name: /send message/i }));
}

describe("ContactForm", () => {
  beforeEach(() => {
    post.mockReset();
    mockUser = null;
  });

  it("sends the message to the API and only then says it was sent", async () => {
    post.mockResolvedValueOnce({ ok: true });
    render(<ContactForm />);
    fillValidForm();
    send();

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post).toHaveBeenCalledWith("/api/contact/", {
      name: "Olena Kovalenko",
      email: "olena@example.com",
      topic: "order",
      message: "Где мой заказ LF-1042?",
      website: "",
    });
    expect(await screen.findByText("Message sent!")).toBeInTheDocument();
  });

  it("shows an error and no success message when sending fails", async () => {
    post.mockRejectedValueOnce(Object.assign(new Error("Network error"), { isNetworkError: true }));
    render(<ContactForm />);
    fillValidForm();
    send();

    expect(await screen.findByRole("alert")).toHaveTextContent(/network error/i);
    expect(screen.queryByText("Message sent!")).not.toBeInTheDocument();
    // What the customer typed is still there to try again.
    expect(screen.getByLabelText(/^message/i)).toHaveValue("Где мой заказ LF-1042?");
  });

  it("puts the server's field errors under the right fields", async () => {
    post.mockRejectedValueOnce(
      Object.assign(new Error("Please choose a topic."), {
        response: { status: 400, data: { error: "x", fields: { topic: "Please choose a topic.", email: "Bad email" } } },
        hasServerMessage: true,
      })
    );
    render(<ContactForm />);
    fillValidForm();
    send();

    expect(await screen.findByText("Please choose a topic.")).toBeInTheDocument();
    expect(screen.getByLabelText(/subject/i)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/email address/i)).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByText("Message sent!")).not.toBeInTheDocument();
  });

  it("checks the form before sending: Latin-only name, a topic, a real message", async () => {
    render(<ContactForm />);
    type(/full name/i, "Олена");
    type(/email address/i, "olena@example.com");
    type(/^message/i, "hi");
    send();

    expect(post).not.toHaveBeenCalled();
    expect(screen.getByText("Use Latin characters only")).toBeInTheDocument();
    expect(screen.getByText("Please choose a topic.")).toBeInTheDocument();
    expect(screen.getByText("Please tell us a little more (at least 10 characters).")).toBeInTheDocument();
    expect(screen.getByLabelText(/full name/i)).toHaveFocus();
  });

  it("fills in a signed-in customer's name and email", async () => {
    mockUser = { first_name: "Ivan", surname: "Petrenko", email: "ivan@example.com" };
    render(<ContactForm />);
    await waitFor(() => expect(screen.getByLabelText(/full name/i)).toHaveValue("Ivan Petrenko"));
    expect(screen.getByLabelText(/email address/i)).toHaveValue("ivan@example.com");
  });
});
