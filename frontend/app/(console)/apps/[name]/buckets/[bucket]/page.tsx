import Link from "next/link";
import { notFound } from "next/navigation";
import { IconChevron, IconGlobe, IconLock } from "@/components/Icons";
import ObjectBrowser from "@/components/ObjectBrowser";
import { ApiError } from "@/lib/api";
import { api } from "@/lib/server-api";
import { measured } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function BucketBrowserPage({ params, searchParams }: {
  params: Promise<{ name: string; bucket: string }>; searchParams: Promise<{ prefix?: string; token?: string }>;
}) {
  const { name, bucket: bucketName } = await params;
  const { prefix = "", token } = await searchParams;
  let app, data;
  try {
    [app, data] = await Promise.all([api.app(name), api.browse(name, bucketName, prefix, token)]);
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 422)) notFound();
    throw e;
  }
  const bucket = app.buckets.find((b) => b.name === bucketName);
  if (!bucket) notFound();
  const pub = bucket.access === "public";
  const nextHref = data.next_token
    ? `/apps/${name}/buckets/${bucketName}?${new URLSearchParams({ ...(prefix ? { prefix } : {}), token: data.next_token })}`
    : null;

  return (
    <main className="container">
      <div>
        <div className="crumbs">
          <Link href="/">개요</Link><IconChevron size={12} />
          <Link href={`/apps/${name}`}>{name}</Link><IconChevron size={12} />
          <Link href={`/apps/${name}?tab=buckets`}>버킷</Link>
        </div>
        <div className="page-header">
          <div>
            <div className="inline" style={{ gap: 10 }}>
              <h1 className="mono" style={{ fontSize: 22 }}>{bucket.name}</h1>
              <span className={`badge ${pub ? "badge-warn" : ""}`}>{pub ? <IconGlobe size={12} /> : <IconLock size={12} />}{pub ? "공개 읽기" : "비공개"}</span>
              {bucket.versioning && <span className="badge">버저닝</span>}
            </div>
            <p>파일 {bucket.objects?.toLocaleString() ?? "—"}개 · {measured(bucket.bytes)}{pub && bucket.public_url ? <> · 공개 주소 <span className="mono">{bucket.public_url}/…</span></> : null}</p>
          </div>
        </div>
      </div>
      <ObjectBrowser app={name} bucket={bucket} data={data} nextHref={nextHref} />
    </main>
  );
}
