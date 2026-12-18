const API_ROOT = "https://5m782q7f45.execute-api.us-east-1.amazonaws.com/dev/";

function resolveApiLink(href: string): string {
    const root = new URL(API_ROOT);
    if (href.startsWith("//") || href.includes("\\") || /%2f|%5c/i.test(href)) {
        throw new Error("The API provided an untrusted link.");
    }
    const destination = new URL(href.startsWith("/") ? href.slice(1) : href, root);
    if (destination.protocol !== "https:" || destination.origin !== root.origin ||
        destination.username || destination.password || !destination.pathname.startsWith(root.pathname)) {
        throw new Error("The API provided an untrusted link.");
    }
    return destination.toString();
}

interface ApiLink {
    href: string;
    rel: string;
}

interface RootResponse {
    messages: string[];
    links: ApiLink[];
}

export async function getWelcomeMessage(): Promise<string> {
    const response = await fetch(API_ROOT);
    const root = await readJson<RootResponse>(response);

    return root.messages?.[0] ?? "Welcome to My Inflation Index.";
}

export interface UploadDescriptor {
    filename: string;
    fileSizeBytes: number;
}

export interface PresignedUpload {
    filename: string;
    key: string;
    uploadUrl: string;
}

export interface UploadSession {
    ticketId: string;
    secret: string;
    uploadPrefix: string;
    uploads: PresignedUpload[];
    expectedFileCount: number;
    expiresInSeconds: number;
}

export interface UploadStatus {
    jobStatus: string;
    uploadDeadlineAt?: number;
    expectedFileCount?: number;
}

export interface UploadRetryOptions {
    maxAttempts?: number;
    retryDelayMs?: number;
}

async function readJson<T>(response: Response): Promise<T> {
    const data = await response.json().catch(() => null);

    if (!response.ok) {
        const message =
            data && typeof data.error === "string"
                ? data.error
                : `Request failed with status ${response.status}`;

        throw new Error(message);
    }

    return data as T;
}

export async function getUploadEndpoint(): Promise<string> {
    const response = await fetch(API_ROOT);
    const root = await readJson<RootResponse>(response);

    const uploadLink = root.links?.find((link) => link.rel === "upload");

    if (!uploadLink?.href) {
        throw new Error("The API root did not provide an upload link.");
    }

    return resolveApiLink(uploadLink.href);
}

export async function createUploadSession(
    files: UploadDescriptor[]
): Promise<UploadSession> {
    const endpoint = await getUploadEndpoint();

    const response = await fetch(endpoint, {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
        },
        body: JSON.stringify({ files }),
    });

    return readJson<UploadSession>(response);
}

export async function getUploadStatus(
    ticketId: string,
    secret: string
): Promise<UploadStatus> {
    const rootResponse = await fetch(API_ROOT);
    const root = await readJson<RootResponse>(rootResponse);
    const statusLink = root.links?.find((link) => link.rel === "upload-status");

    if (!statusLink?.href) {
        throw new Error("The API root did not provide an upload status link.");
    }

    const endpoint = resolveApiLink(statusLink.href);
    const response = await fetch(endpoint, {
        redirect: "error",
        headers: {
            Authorization: `Ticket ${ticketId}:${secret}`,
        },
    });

    return readJson<UploadStatus>(response);
}

export async function uploadPdf(
    uploadUrl: string,
    file: File,
    options: UploadRetryOptions = {}
): Promise<void> {
    const maxAttempts = Math.max(1, Math.floor(options.maxAttempts ?? 3));
    const retryDelayMs = Math.max(0, options.retryDelayMs ?? 500);

    for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
        let response: Response;
        try {
            response = await fetch(uploadUrl, {
                method: "PUT",
                headers: {
                    "Content-Type": "application/pdf",
                },
                body: file,
            });
        } catch (error) {
            if (attempt === maxAttempts) throw error;
            await waitBeforeRetry(retryDelayMs, attempt);
            continue;
        }

        if (response.ok) return;

        const retryable =
            response.status === 408 ||
            response.status === 429 ||
            (response.status >= 500 && response.status <= 599);
        if (!retryable || attempt === maxAttempts) {
            throw new Error(`Uploading ${file.name} failed with status ${response.status}`);
        }

        await waitBeforeRetry(retryDelayMs, attempt);
    }
}

function waitBeforeRetry(baseDelayMs: number, attempt: number): Promise<void> {
    const delay = Math.min(baseDelayMs * 2 ** (attempt - 1), 2_000);
    return new Promise((resolve) => setTimeout(resolve, delay));
}
