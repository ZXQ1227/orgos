"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { readQueryParam } from "../../lib/use-organizations";

export default function OperationsRedirectPage() {
  const router = useRouter();
  useEffect(() => {
    const orgId = readQueryParam("orgId");
    const target = orgId ? `/inbox?orgId=${encodeURIComponent(orgId)}` : "/inbox";
    router.replace(target);
  }, [router]);

  return <main className="loading">正在前往「需我处理」…</main>;
}
