import { afterEach, describe, expect, it, vi } from "vitest";
import { getUploadStatus, uploadPdf, type UploadStatus } from "../src/api";

afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
});

describe("uploadPdf", () => {
    it("retries transient server errors before succeeding", async () => {
        const fetchMock = vi
            .fn()
            .mockResolvedValueOnce({ ok: false, status: 503 })
            .mockResolvedValueOnce({ ok: true, status: 200 });
        vi.stubGlobal("fetch", fetchMock);

        await expect(
            uploadPdf("https://upload.example/file", new File(["pdf"], "statement.pdf"), {
                maxAttempts: 3,
                retryDelayMs: 0,
            })
        ).resolves.toBeUndefined();

        expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it("does not retry a non-retryable client error", async () => {
        const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 403 });
        vi.stubGlobal("fetch", fetchMock);

        await expect(
            uploadPdf("https://upload.example/file", new File(["pdf"], "statement.pdf"), {
                maxAttempts: 3,
                retryDelayMs: 0,
            })
        ).rejects.toThrow("403");

        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("stops after the configured attempts for network errors", async () => {
        const fetchMock = vi.fn().mockRejectedValue(new Error("network down"));
        vi.stubGlobal("fetch", fetchMock);

        await expect(
            uploadPdf("https://upload.example/file", new File(["pdf"], "statement.pdf"), {
                maxAttempts: 2,
                retryDelayMs: 0,
            })
        ).rejects.toThrow("network down");

        expect(fetchMock).toHaveBeenCalledTimes(2);
    });
});

describe("getUploadStatus", () => {
    it("preserves typed optional failure and links fields", async () => {
        const expected: UploadStatus = {
            jobStatus: "FAILED",
            failure: { code: "INSUFFICIENT_DATA", message: "Upload more history", userActionable: true },
            links: [{ rel: "upload", href: "/spending-history" }],
        };
        const fetchMock = vi.fn()
            .mockResolvedValueOnce({ ok: true, json: async () => ({ links: [{ rel: "upload-status", href: "pii-report-status" }] }) })
            .mockResolvedValueOnce({ ok: true, json: async () => expected });
        vi.stubGlobal("fetch", fetchMock);
        expect(await getUploadStatus("ticket", "secret")).toEqual(expected);
    });
    it.each([
        "https://attacker.example/status",
        "//attacker.example/status",
        "../outside",
        "https://5m782q7f45.execute-api.us-east-1.amazonaws.com/other/status",
    ])("rejects an untrusted status link %s without sending credentials", async (href) => {
        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => ({ links: [{ rel: "upload-status", href }] }),
        });
        vi.stubGlobal("fetch", fetchMock);

        await expect(getUploadStatus("ticket", "secret")).rejects.toThrow();
        expect(fetchMock).toHaveBeenCalledTimes(1);
    });

    it("uses the protected status link and Ticket authorization scheme", async () => {
        const fetchMock = vi
            .fn()
            .mockResolvedValueOnce({
                ok: true,
                json: async () => ({
                    links: [{ rel: "upload-status", href: "pii-report-status" }],
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                json: async () => ({ jobStatus: "UPLOAD_EXPIRED", uploadDeadlineAt: 2000 }),
            });
        vi.stubGlobal("fetch", fetchMock);

        const status = await getUploadStatus("01ARZ3NDEKTSV4RRFFQ69G5FAV", "secret-token");

        expect(status.jobStatus).toBe("UPLOAD_EXPIRED");
        expect(fetchMock.mock.calls[1][1]).toMatchObject({
            headers: { Authorization: "Ticket 01ARZ3NDEKTSV4RRFFQ69G5FAV:secret-token" },
            redirect: "error",
        });
    });
});