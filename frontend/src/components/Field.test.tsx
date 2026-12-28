import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { TextField, checkAll, useField } from "./Field";

afterEach(cleanup);

function WordForm() {
  const word = useField((v) => (v.trim() === "ok" ? null : "Enter the word ok."));
  const [saved, setSaved] = useState(false);
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (checkAll([word])) setSaved(true);
      }}
    >
      <TextField label="Word" field={word} />
      <button type="submit">Save</button>
      {saved && <p>Saved</p>}
    </form>
  );
}

const input = () => screen.getByLabelText("Word") as HTMLInputElement;
const errorText = () => screen.queryByRole("alert")?.textContent ?? null;

function typeAndLeave(value: string) {
  act(() => input().focus());
  fireEvent.change(input(), { target: { value } });
  act(() => input().blur());
}

describe("blur-first validation", () => {
  it("shows nothing while typing in a fresh field", () => {
    render(<WordForm />);
    act(() => input().focus());
    fireEvent.change(input(), { target: { value: "n" } });
    expect(errorText()).toBeNull();
    expect(input().getAttribute("aria-invalid")).toBeNull();
  });

  it("checks the field when you leave it", () => {
    render(<WordForm />);
    typeAndLeave("nope");
    expect(errorText()).toBe("Enter the word ok.");
    expect(input().getAttribute("aria-invalid")).toBe("true");
  });

  // Regression: the error used to vanish here, so clicking the button seemed to do nothing.
  it("keeps the error when submit moves focus back to the field", () => {
    render(<WordForm />);
    typeAndLeave("nope");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(errorText()).toBe("Enter the word ok.");
    expect(document.activeElement).toBe(input());
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("shows the error on submit for a field nobody touched", () => {
    render(<WordForm />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(errorText()).toBe("Enter the word ok.");
  });

  it("clears the error as soon as you focus the field yourself", () => {
    render(<WordForm />);
    typeAndLeave("nope");
    act(() => input().focus());
    expect(errorText()).toBeNull();
  });

  it("clears the error on the first corrective keystroke", () => {
    render(<WordForm />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.change(input(), { target: { value: "o" } });
    expect(errorText()).toBeNull();
  });

  it("submits when the value is valid", () => {
    render(<WordForm />);
    typeAndLeave("ok");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText("Saved")).toBeTruthy();
  });
});
