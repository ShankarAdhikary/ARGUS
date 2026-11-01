import { useEffect, useState } from "react";
import { addCaseToWatchlist, addWatchlistItem, listWatchlists } from "../lib/api";
import type { Watchlist } from "../types";
import { useT } from "../i18n";

type Props = { entity: { type: string; value: string } } | { caseId: string };

/** Pick one of your watchlists and add this entity (or all of a case's pinned entities) to it. */
export default function AddToWatchlist(props: Props) {
  const t = useT();
  const [lists, setLists] = useState<Watchlist[]>([]);
  const [choice, setChoice] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => { listWatchlists().then(setLists).catch(() => undefined); }, []);

  async function add(id: string) {
    if (!id) return;
    setMsg(null);
    try {
      if ("entity" in props) {
        await addWatchlistItem(id, props.entity.type, props.entity.value);
        setMsg({ ok: true, text: t("saved.added", { name: lists.find((l) => l.watchlist_id === id)?.name ?? "" }) });
      } else {
        const out = await addCaseToWatchlist(id, props.caseId, sessionStorage.getItem(`justification:${props.caseId}`) ?? undefined);
        setMsg({ ok: true, text: t("saved.from_case_done", { added: out.added, skipped: out.skipped }) });
      }
    } catch (e) {
      const text = e instanceof Error ? e.message : "Could not add.";
      setMsg({ ok: false, text: /already/i.test(text) ? t("saved.already") : text });
    } finally { setChoice(""); }
  }

  if (!lists.length) return null;
  return (
    <span className="add-watchlist">
      <select aria-label={"entity" in props ? t("saved.add_to_list") : t("saved.from_case")} value={choice} onChange={(e) => { setChoice(e.target.value); void add(e.target.value); }} style={{ width: "auto" }}>
        <option value="">{"entity" in props ? t("saved.add_to_list") : t("saved.from_case")}</option>
        {lists.map((l) => <option key={l.watchlist_id} value={l.watchlist_id}>{l.name}</option>)}
      </select>
      {msg && <span className={msg.ok ? "hint" : "error"} role="status"> {msg.text}</span>}
    </span>
  );
}
