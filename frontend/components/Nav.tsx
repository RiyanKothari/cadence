import Link from "next/link";

export default function Nav() {
  return (
    <div className="wrap nav">
      <Link href="/" className="brand"><i />Cadence</Link>
      <nav>
        <Link href="/recruiter">Interviews</Link>
        <Link href="/ops">Ops</Link>
        <Link href="/audit">Audit</Link>
        <Link href="/architecture">Architecture</Link>
      </nav>
    </div>
  );
}
