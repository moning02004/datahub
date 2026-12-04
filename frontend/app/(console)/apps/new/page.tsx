import Link from "next/link";
import NewAppForm from "@/components/NewAppForm";
import { IconChevron } from "@/components/Icons";

export const metadata = { title: "새 앱 · Data Console" };

export default function NewAppPage() {
  return (
    <main className="container">
      <div>
        <div className="crumbs"><Link href="/">개요</Link><IconChevron size={12} /><span>새 앱</span></div>
        <div className="page-header">
          <div><h1>새 앱</h1><p>앱 하나에 필요한 데이터베이스, 버킷, 액세스 키를 한 번에 만들어요.</p></div>
        </div>
      </div>
      <NewAppForm />
    </main>
  );
}
