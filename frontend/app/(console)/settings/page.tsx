import SettingsForm from "@/components/SettingsForm";
import { api } from "@/lib/server-api";

export const dynamic = "force-dynamic";
export const metadata = { title: "설정 · Data Console" };

export default async function SettingsPage() {
  const settings = await api.settings();
  return (
    <main className="container">
      <div className="page-header">
        <div><h1>설정</h1><p>여기서 바꾼 값은 저장하면 바로 적용돼요. 다시 시작하지 않아도 돼요.</p></div>
      </div>
      <SettingsForm initial={settings} />
    </main>
  );
}
