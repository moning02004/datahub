import AccountsCard from "@/components/AccountsCard";
import AddressesCard from "@/components/AddressesCard";
import DiskCard from "@/components/DiskCard";
import SettingsForm from "@/components/SettingsForm";
import SystemInfoCard from "@/components/SystemInfoCard";
import { api } from "@/lib/server-api";

export const dynamic = "force-dynamic";
export const metadata = { title: "설정 · Data Console" };

export default async function SettingsPage() {
  const [settings, system, users, addresses, overview] = await Promise.all([
    api.settings(), api.systemInfo(), api.users(), api.addresses(), api.overview().catch(() => null),
  ]);
  return (
    <main className="container">
      <div className="page-header"><div><h1>설정</h1></div></div>
      <div style={{ display: "grid", gap: 20 }}>
        <AccountsCard users={users} />
        <AddressesCard initial={addresses} />
        <SettingsForm initial={settings} />
        {overview && <DiskCard o={overview} />}
        <SystemInfoCard info={system} />
      </div>
    </main>
  );
}
