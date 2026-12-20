"use client";
export default function Error({ error, reset }: { error: Error; reset: () => void }) {
  return (
    <main className="wrap stack" style={{ paddingTop: 48 }}>
      <h1>This review couldn&apos;t be shown</h1>
      <div className="notice warn">{error?.message || "Unknown error"}</div>
      <div className="row"><button className="btn primary" onClick={reset}>Try again</button><a className="btn" href="/recruiter">Back to interviews</a></div>
    </main>
  );
}
