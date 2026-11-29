import NewAppForm from "@/components/NewAppForm";

export default function NewAppPage() {
  return (
    <main className="container">
      <div>
        <div className="eyebrow">New app</div>
        <h1>새 앱 등록</h1>
        <p className="muted" style={{ margin: "4px 0 0" }}>앱 하나에 필요한 DB, 버킷, 볼륨, 계정을 한 번에 만들어요.</p>
      </div>
      <NewAppForm />
    </main>
  );
}
