import SettingsForm from "@/components/SettingsForm";
import SystemInfoCard from "@/components/SystemInfoCard";
import { api } from "@/lib/server-api";

export const dynamic = "force-dynamic";
export const metadata = { title: "설정 · Data Console" };

export default async function SettingsPage() {
  const [settings, system] = await Promise.all([api.settings(), api.systemInfo()]);
  return (
    <main className="container">
      <div className="page-header">
        <div><h1>설정</h1><p>버킷 버저닝 보관 기간은 저장하면 바로 적용돼요. 시스템 정보는 .env 값이라 보기만 해요.</p></div>
      </div>
      <div style={{ display: "grid", gap: 20 }}>
        <SettingsForm initial={settings} />
        <SystemInfoCard info={system} />
      </div>
    </main>
  );
}
