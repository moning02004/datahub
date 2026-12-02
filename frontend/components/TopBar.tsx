import Link from "next/link";
import NavLinks from "./NavLinks";
import ThemeToggle from "./ThemeToggle";
import UserMenu from "./UserMenu";
import { Logo } from "./Icons";

export default function TopBar({ user }: { user: string }) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="brand">
          <span className="brand-mark"><Logo size={16} /></span>
          Data Console
        </Link>
        <NavLinks />
        <div className="inline" style={{ gap: 6 }}>
          <ThemeToggle />
          <UserMenu user={user} />
        </div>
      </div>
    </header>
  );
}
