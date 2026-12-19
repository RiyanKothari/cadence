"use client";
// The first thing a candidate is asked: which languages they're comfortable in, and which to use today.
// The questions are then prepared in that language, on exactly the same topics as everyone else's.
import { useState } from "react";
import { api } from "@/lib/api";

export default function LanguageStep({ token, offered, known, onDone }: {
  token: string; offered: { code: string; label: string }[]; known: string[]; onDone: () => void;
}) {
  const [ok, setOk] = useState<string[]>(known.length ? known : []);
  const [choice, setChoice] = useState(known[0] || "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const toggle = (c: string) => {
    const next = ok.includes(c) ? ok.filter((x) => x !== c) : [...ok, c];
    setOk(next);
    if (!next.includes(choice)) setChoice(next[0] || "");
  };
  async function save() {
    setBusy(true);
    setErr("");
    try {
      await api(`/api/s/${token}/language`, { method: "POST", body: JSON.stringify({ comfortable: ok, choice }) });
      onDone();
    } catch (e: any) {
      setErr(e?.message || "That didn't save. Try again.");
      setBusy(false);
    }
  }
  return (
    <div className="stack fade-in">
      <h1 style={{ fontSize: 38 }}>Which languages are you comfortable speaking?</h1>
      <p>Pick every one you&apos;re at ease in. You&apos;re asked about the same things in any language, and scored the same way: the
        language never counts for or against you.</p>
      <div className="stack" role="group" aria-label="Languages you're comfortable in" style={{ gap: 8 }}>
        {offered.map((l) => (
          <label key={l.code} className="check panel" style={{ padding: "12px 16px", fontWeight: 500 }}>
            <input type="checkbox" checked={ok.includes(l.code)} onChange={() => toggle(l.code)} /> {l.label}
          </label>
        ))}
      </div>
      {ok.length > 1 && (
        <div>
          <label htmlFor="lang-choice">Which should we use today?</label>
          <select id="lang-choice" value={choice} onChange={(e) => setChoice(e.target.value)} style={{ maxWidth: 320 }}>
            {offered.filter((l) => ok.includes(l.code)).map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
          </select>
          <div className="hint">You can mix in English words in a Hindi interview; Maya understands Hinglish.</div>
        </div>
      )}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row wrapflex">
        <button className="btn primary lg" disabled={!ok.length || !choice || busy} onClick={save}>{busy ? "Preparing your questions…" : "Continue"}</button>
        {busy && <span className="small dim">A few seconds while Maya prepares the questions in your language.</span>}
      </div>
    </div>
  );
}
