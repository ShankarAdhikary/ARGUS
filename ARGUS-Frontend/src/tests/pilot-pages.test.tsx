import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Login from "../pages/Login";
import Search from "../pages/Search";
import NetworkExplorer from "../pages/NetworkExplorer";
import MergeQueue from "../pages/MergeQueue";
import { centrality, decideMerge, listCases, mergeQueue, networkAccused, searchFirs } from "../lib/api";

const auth = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));

vi.mock("../lib/auth", () => ({ useAuth: () => auth.value }));
vi.mock("../i18n", () => ({
  useT: () => (key: string) => key,
  useI18n: () => ({ t: (key: string) => key, lang: "en", setLang: vi.fn() }),
}));
vi.mock("../lib/api", () => ({
  API_BASE_URL: "", getToken: () => null, login: vi.fn(), changeRequiredPassword: vi.fn(),
  mfaEnrollBegin: vi.fn(), mfaEnrollComplete: vi.fn(), mfaVerify: vi.fn(),
  searchFirs: vi.fn(), resolveCheck: vi.fn(), createSavedSearch: vi.fn(), entityTypeGuess: () => "person",
  listCases: vi.fn(), centrality: vi.fn(), networkAccused: vi.fn(), networkPhone: vi.fn(),
  networkFinancial: vi.fn(), networkPath: vi.fn(), addCaseEntity: vi.fn(), logAudit: vi.fn(),
  mergeQueue: vi.fn(), decideMerge: vi.fn(),
}));
vi.mock("../components/NetworkGraph", () => ({
  default: ({ elements, onEdgeClick }: { elements: { nodes: unknown[]; edges: Array<{ data: { id: string } }> }; onEdgeClick?: (id: string) => void }) =>
    <div data-testid="network-graph">{elements.nodes.length} nodes, {elements.edges.length} edges
      {elements.edges.map((edge) => <button key={edge.data.id} onClick={() => onEdgeClick?.(edge.data.id)}>Inspect {edge.data.id}</button>)}
    </div>,
}));
vi.mock("../components/SightingForm", () => ({ default: () => <div /> }));

function page(element: React.ReactNode, route = "/") {
  return render(<MemoryRouter initialEntries={[route]}>{element}</MemoryRouter>);
}

beforeEach(() => {
  auth.value = { user: null, authConfig: { mode: "local" }, login: vi.fn(), completeSession: vi.fn(), startSso: vi.fn() };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => [] }));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

describe("pilot page flows", () => {
  it("login shows a failed sign-in and never navigates", async () => {
    const login = vi.fn().mockRejectedValue(new Error("Invalid employee ID or password."));
    auth.value = { ...auth.value, login };
    page(<Login />, "/login");
    fireEvent.change(screen.getByLabelText("auth.employee_id"), { target: { value: "SYN001" } });
    fireEvent.change(screen.getByLabelText("auth.password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: /auth.sign_in/ }));
    expect(login).toHaveBeenCalledWith("SYN001", "wrong");
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Invalid employee ID or password.");
  });

  it("search displays only the API result and its FIR citation", async () => {
    vi.mocked(searchFirs).mockResolvedValue({ count: 1, results: [{ fir_id: "SYN-001", accused: "Synthetic Person", description: "Fictional test" }] } as never);
    page(<Search />, "/search");
    fireEvent.change(screen.getByRole("textbox", { name: "search.title" }), { target: { value: "Synthetic" } });
    fireEvent.click(screen.getByRole("button", { name: "common.search" }));
    await waitFor(() => expect(searchFirs).toHaveBeenCalledWith("Synthetic"));
    expect(await screen.findByText("Synthetic Person")).toBeTruthy();
    expect(screen.getByText(/FIR SYN-001/)).toBeTruthy();
  });

  it("network explorer expands a focused person into FIR and phone nodes", async () => {
    auth.value = { ...auth.value, user: { full_name: "Synthetic Officer", role: "investigator" } };
    vi.mocked(listCases).mockResolvedValue([]);
    vi.mocked(centrality).mockResolvedValue([]);
    vi.mocked(networkAccused).mockResolvedValue({ linked_firs: ["SYN-001"], phones: ["9000000001"] } as never);
    page(<NetworkExplorer />, "/network?focus=Synthetic%20Person&type=person");
    await waitFor(() => expect(networkAccused).toHaveBeenCalled());
    expect(await screen.findByText("3 nodes, 2 edges")).toBeTruthy();
  });

  it("network explorer exposes recorded source line for a link without inventing confidence", async () => {
    auth.value = { ...auth.value, user: { full_name: "Synthetic Officer", role: "investigator" } };
    vi.mocked(listCases).mockResolvedValue([]);
    vi.mocked(centrality).mockResolvedValue([]);
    vi.mocked(networkAccused).mockResolvedValue({ linked_firs: ["SYN-001"], phones: [], linked_fir_sources: {
      "SYN-001": { source_record_id: "SYN-001", source_file_id: "raw/synthetic.json", source_line: 4, confidence: null },
    } } as never);
    page(<NetworkExplorer />, "/network?focus=Synthetic%20Person&type=person");
    fireEvent.click(await screen.findByRole("button", { name: /Inspect person:Synthetic Person-e0/ }));
    expect(screen.getByText("Source line: 4")).toBeTruthy();
    expect(screen.getByText(/Confidence: unscored/)).toBeTruthy();
  });

  it("merge approval is available to a supervisor and records the selected request", async () => {
    auth.value = { ...auth.value, user: { full_name: "Synthetic Supervisor", role: "supervisor" } };
    vi.mocked(mergeQueue).mockResolvedValue([{ merge_id: "SYN-M1", status: "pending_approval", case_id: "SYN-C1",
      primary_suspect_id: "Synthetic A", duplicate_suspect_id: "Synthetic Alias", reason: "Synthetic alias evidence",
      created_by: "Synthetic Investigator", created_at: "2026-01-01T00:00:00Z" }] as never);
    vi.mocked(decideMerge).mockResolvedValue({} as never);
    page(<MergeQueue />, "/merge-queue");
    fireEvent.click(await screen.findByRole("button", { name: "merge.approve" }));
    await waitFor(() => expect(decideMerge).toHaveBeenCalledWith("SYN-M1", "approve", ""));
    expect(await screen.findByRole("status")).toHaveProperty("textContent", "merge.approved_ok");
  });
});
