import { Button } from "@mantine/core";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { ConfirmDialog, FileDropzone } from "@/components";
import { ACCEPT_CV } from "@/lib/files";
import { renderWithProviders } from "@/test/render";

function Harness({ onConfirm, requireText }: { onConfirm: () => void; requireText?: string }) {
  const [opened, setOpened] = useState(false);
  return (
    <>
      <Button onClick={() => setOpened(true)}>Delete job</Button>
      <ConfirmDialog
        opened={opened}
        onClose={() => setOpened(false)}
        onConfirm={onConfirm}
        title="Delete this job?"
        confirmLabel="Delete job permanently"
        requireText={requireText}
        danger
      >
        The job, its drafts and its history are removed.
      </ConfirmDialog>
    </>
  );
}

describe("ConfirmDialog", () => {
  it("opens as a named dialog with focus on Cancel", async () => {
    renderWithProviders(<Harness onConfirm={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete this job?" });
    expect(dialog).toHaveTextContent("The job, its drafts and its history are removed.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus());
  });

  it("closes on Escape without confirming and gives focus back to the opener", async () => {
    const onConfirm = vi.fn();
    renderWithProviders(<Harness onConfirm={onConfirm} />);
    const opener = screen.getByRole("button", { name: "Delete job" });
    await userEvent.click(opener);
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onConfirm).not.toHaveBeenCalled();
    await waitFor(() => expect(opener).toHaveFocus());
  });

  it("keeps Tab inside the dialog", async () => {
    renderWithProviders(<Harness onConfirm={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    const dialog = await screen.findByRole("dialog");
    await waitFor(() => expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus());
    for (let presses = 0; presses < 6; presses += 1) {
      await userEvent.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
  });

  it("confirms with the confirm button", async () => {
    const onConfirm = vi.fn();
    renderWithProviders(<Harness onConfirm={onConfirm} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete job permanently" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("can require a typed word first", async () => {
    const onConfirm = vi.fn();
    renderWithProviders(<Harness onConfirm={onConfirm} requireText="DELETE" />);
    await userEvent.click(screen.getByRole("button", { name: "Delete job" }));
    const confirm = await screen.findByRole("button", { name: "Delete job permanently" });
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Type DELETE to confirm"), "DELETE");
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});

describe("FileDropzone", () => {
  function pdf(name: string, bytes: number): File {
    return new File([new Uint8Array(bytes)], name, { type: "application/pdf" });
  }

  it("explains its limits and hands accepted files to the page", async () => {
    const onFiles = vi.fn();
    const { container } = renderWithProviders(
      <FileDropzone label="Add your CV" accept={ACCEPT_CV} maxSizeBytes={1024} onFiles={onFiles} />,
    );
    expect(screen.getByText(/PDF or DOCX, up to 1 KB\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose file" })).toBeInTheDocument();

    const input = container.querySelector<HTMLInputElement>('input[type="file"]');
    expect(input).not.toBeNull();
    await userEvent.upload(input!, pdf("cv.pdf", 100));
    await waitFor(() => expect(onFiles).toHaveBeenCalledTimes(1));
    expect((onFiles.mock.calls[0]?.[0] as File[]).map((file) => file.name)).toEqual(["cv.pdf"]);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("names each refused file and the reason", async () => {
    const onFiles = vi.fn();
    const { container } = renderWithProviders(
      <FileDropzone label="Add your CV" accept={ACCEPT_CV} maxSizeBytes={1024} onFiles={onFiles} />,
    );
    const input = container.querySelector<HTMLInputElement>('input[type="file"]')!;
    await userEvent.upload(input, pdf("huge.pdf", 5000));
    const problems = await screen.findByRole("alert");
    expect(problems).toHaveTextContent("huge.pdf: Too large. The limit is 1 KB.");
    expect(onFiles).not.toHaveBeenCalled();
  });

  it("shows errors the server reported per file", () => {
    renderWithProviders(
      <FileDropzone
        label="Add documents"
        accept={ACCEPT_CV}
        maxSizeBytes={1024}
        maxFiles={3}
        onFiles={() => {}}
        fileErrors={{ "scan.pdf": "No text could be read from this PDF." }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "scan.pdf: No text could be read from this PDF.",
    );
    expect(screen.getByRole("button", { name: "Choose files" })).toBeInTheDocument();
  });
});
