import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import UploadFile from "../src/components/UploadFile";

const api = vi.hoisted(() => ({
    createUploadSession: vi.fn(),
    uploadPdf: vi.fn(),
    getUploadStatus: vi.fn(),
}));

vi.mock("../src/api", () => api);

describe("UploadFile upload status", () => {
    beforeEach(() => {
        vi.clearAllMocks();
        api.createUploadSession.mockResolvedValue({
            ticketId: "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            secret: "secret-token",
            uploadPrefix: "uploads/01ARZ3NDEKTSV4RRFFQ69G5FAV/",
            uploads: [{ filename: "statement.pdf", key: "key", uploadUrl: "https://upload" }],
            expectedFileCount: 1,
            expiresInSeconds: 900,
        });
        api.uploadPdf.mockResolvedValue(undefined);
        api.getUploadStatus.mockResolvedValue({
            jobStatus: "UPLOAD_EXPIRED",
            uploadDeadlineAt: 2000,
        });
    });

    it("shows expiry and tells the user to start a new batch", async () => {
        const user = userEvent.setup();
        const { container } = render(
            <UploadFile isImporting={false} onImportComplete={vi.fn()} />
        );
        const fileInput = container.querySelector('input[type="file"]');
        if (!fileInput) throw new Error("Dropzone file input was not rendered");
        await user.upload(
            fileInput,
            new File([new Uint8Array(1_048_576)], "statement.pdf", {
                type: "application/pdf",
            })
        );
        await user.click(screen.getByRole("button", { name: "Upload Statements" }));
        await screen.findByText(/uploaded successfully/i);
        await user.click(screen.getByRole("button", { name: "Check upload status" }));

        await waitFor(() =>
            expect(screen.getByRole("alert")).toHaveTextContent(/expired.*start a new batch/i)
        );
        expect(api.getUploadStatus).toHaveBeenCalledWith(
            "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "secret-token"
        );
    });

    it.each([
        ["FAILED", "INSUFFICIENT_DATA", true, "Please upload four months of history."],
        ["FAILED", "PROCESSING_FAILED", false, "Something went wrong on our end."],
        ["UPLOAD_EXPIRED", "UPLOAD_EXPIRED", true, "The API says to upload again."],
    ])("displays the API failure message for %s / %s without an upload link", async (jobStatus, code, userActionable, message) => {
        api.getUploadStatus.mockResolvedValue({
            jobStatus,
            failure: { code, message, userActionable },
            links: [{ rel: "upload", href: "/spending-history", label: "Start over" }],
        });
        const user = userEvent.setup();
        const { container } = render(<UploadFile isImporting={false} onImportComplete={vi.fn()} />);
        const input = container.querySelector('input[type="file"]');
        if (!input) throw new Error("Dropzone file input was not rendered");
        await user.upload(input, new File([new Uint8Array(1_048_576)], "statement.pdf", { type: "application/pdf" }));
        await user.click(screen.getByRole("button", { name: "Upload Statements" }));
        await screen.findByText(/uploaded successfully/i);
        await user.click(screen.getByRole("button", { name: "Check upload status" }));

        expect(await screen.findByRole("alert")).toHaveTextContent(message);
        expect(screen.queryByText(/uploaded successfully/i)).not.toBeInTheDocument();
        expect(screen.queryByRole("link", { name: "Start over" })).not.toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "Start over" })).not.toBeInTheDocument();
    });

    it("shows processing completion after a previous failure", async () => {
        api.getUploadStatus
            .mockResolvedValueOnce({ jobStatus: "FAILED", failure: { code: "PROCESSING_FAILED", message: "Failed", userActionable: false } })
            .mockResolvedValueOnce({ jobStatus: "COMPLETED" });
        const user = userEvent.setup();
        const { container } = render(<UploadFile isImporting={false} onImportComplete={vi.fn()} />);
        const input = container.querySelector('input[type="file"]');
        if (!input) throw new Error("Dropzone file input was not rendered");
        await user.upload(input, new File([new Uint8Array(1_048_576)], "statement.pdf", { type: "application/pdf" }));
        await user.click(screen.getByRole("button", { name: "Upload Statements" }));
        await screen.findByText(/uploaded successfully/i);
        await user.click(screen.getByRole("button", { name: "Check upload status" }));
        await screen.findByRole("alert");
        await user.click(screen.getByRole("button", { name: "Check upload status" }));
        expect(await screen.findByRole("status")).toHaveTextContent(/processing.*complete/i);
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
});