"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { readQueryParam } from "../../lib/use-organizations";

/**
 * Legacy route compatibility stub.
 * Task dispatch now lives inline inside `/tasks`; Agent capability management lives in `/organization?tab=agents`.
 */
export default function LegacyDispatchRedirect() {
  const router = useRouter();
  const [target, setTarget] = useState("/organization?tab=agents");

  useEffect(() => {
    const orgId = readQueryParam("orgId");
    const taskId = readQueryParam("taskId");
    const tab = readQueryParam("tab");

    const params = new URLSearchParams();
    if (orgId) params.set("orgId", orgId);

    let destination: string;
    if (taskId) {
      params.set("selected", taskId);
      destination = `/tasks?${params}`;
    } else if (tab === "tasks") {
      const q = params.toString();
      destination = q ? `/tasks?${q}` : "/tasks";
    } else {
      params.set("tab", "agents");
      destination = `/organization?${params}`;
    }

    setTarget(destination);
    router.replace(destination);
  }, [router]);

  return (
    <main className="loading">
      <div className="loading-inner">
        <span>任务分派已合并至「任务」页，Agent 能力管理已合并至「组织与 Agent」，正在跳转…</span>
        <Link className="text-button" href={target}>立即前往 →</Link>
      </div>
    </main>
  );
}
