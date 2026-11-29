import Link from "next/link";
import ThemeToggle from "./ThemeToggle";
import NavLinks from "./NavLinks";

export default function TopBar() {
  return (
    <header style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 24, padding: "0 32px", minHeight: 60, borderBottom: "1px solid var(--line)", background: "var(--panel)" }}>
      <Link href="/" className="mono" style={{ display: "flex", alignItems: "center", gap: 10, fontWeight: 600, fontSize: 15, color: "var(--text)" }}>
        <span aria-hidden="true" style={{ display: "grid", gridTemplateColumns: "repeat(2, 7px)", gap: 2 }}>
          <span style={{ height: 7, background: "var(--accent-ink)" }} /><span style={{ height: 7, background: "var(--dim)" }} />
          <span style={{ height: 7, background: "var(--dim)" }} /><span style={{ height: 7, background: "var(--accent-ink)" }} />
        </span>
        data/console
      </Link>
      <NavLinks />
      <ThemeToggle />
    </header>
  );
}
