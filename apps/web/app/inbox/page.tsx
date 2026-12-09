"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "../../components/icon";
import { OrganizationSwitcher } from "../../components/organization-switcher";
import { Notices, PageHeader } from "../../components/page-parts";
import { SideDrawer } from "../../components/side-drawer";
import { StatusBadge } from "../../components/status-badge";
import { TaskAcceptancePanel } from "../../components/task-acceptance-panel";
import { WorkbenchShell } from "../../components/workbench-shell";
import { apiJson, errorMessage, postJson } from "../../lib/api";
import { useAdaptivePolling } from "../../lib/use-adaptive-polling";
import { useOrganizations } from "../../lib/use-organizations";

type InboxItem = {
  id: string;
  kind: string;
  category: string;
  priority: "critical" | "high" | "normal" | "low";
  title: string;
  description: string;
  occurred_at: string;
  status?: string | null;
  task_id?: string | null;
  run_id?: string | null;
  reference_id?: string | null;
  content_hash?: string | null;
  href: string;
  action_label: string;
};

type InboxSummary = {
  total: number;
  critical: number;
  high: number;
  normal: number;
  low: number;
  by_category: Record<string, number>;
  is_complete: boolean;
  truncated_sources: string[];
};

type InboxPage = {
  items: InboxItem[];
  summary: InboxSummary;
  total: number;
  has_more: boolean;
};

const kindLabels: Record<string, string> = {
  plan_approval: "待确认作战计划",
  dispatch_approval: "分派确认",
  attention_task: "任务待介入",
  review_task: "交付待验收",
  execution_approval: "高风险执行审批",
  failed_run: "执行失败",
  tool_approval: "工具调用审批",
  recovery_required: "结果待核实",
  skill_ready_to_enable: "新技能待启用",
};

const priorityLabels: Record<string, string> = {
  critical: "紧急",
  high: "高优",
  normal: "推荐",
  low: "低优",
};

export default function ExceptionInboxPage() {
  const { organizations, orgId, setOrgId, loading: orgsLoading, error: orgsError } = useOrganizations();
  const loadSeq = useRef(0);

  const [items, setItems] = useState<InboxItem[]>([]);
  const [summary, setSummary] = useState<InboxSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [reviewTaskId, setReviewTaskId] = useState("");
  const [reviewTaskTitle, setReviewTaskTitle] = useState("");

  const loadInbox = useCallback(async (id: string, silent = false) => {
    if (!id) return;
    const seq = ++loadSeq.current;
    if (!silent) {
      setLoading(true);
      setError("");
    }
    try {
      const page = await apiJson<InboxPage>(`/organizations/${id}/operations/inbox?limit=50&offset=0`);
      if (seq !== loadSeq.current) return;
      setItems(page.items);
      setSummary(page.summary);
    } catch (cause) {
      if (seq === loadSeq.current && !silent) {
        setError(errorMessage(cause, "待处理事项加载失败"));
      }
    } finally {
      if (seq === loadSeq.current && !silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    setItems([]);
    setSummary(null);
    setReviewTaskId("");
    setError("");
    setNotice("");
    if (orgId) void loadInbox(orgId);
    else setLoading(false);
    return () => {
      loadSeq.current += 1;
    };
  }, [orgId, loadInbox]);

  useAdaptivePolling(
    async () => {
      if (!orgId) return;
      await loadInbox(orgId, true);
    },
    { enabled: Boolean(orgId), isActive: (summary?.total || 0) > 0, fastMs: 5000, idleMs: 15000 },
  );

  async function runInline(itemId: string, fn: () => Promise<void>, successMsg: string) {
    setBusyId(itemId);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(successMsg);
      await loadInbox(orgId, true);
    } catch (cause) {
      setError(errorMessage(cause, "操作失败"));
    } finally {
      setBusyId("");
    }
  }

  if (orgsLoading) return <main className="loading">正在加载需我处理…</main>;
  if (!organizations.length) {
    return (
      <main className="onboarding">
        <img src="/orgos-logo.png" alt="OrgOS" className="onboarding-logo" />
        <h1>请先创建公司</h1>
        <Link href="/">返回指挥台</Link>
      </main>
    );
  }

  return (
    <WorkbenchShell
      activePath="/inbox"
      title="需我处理"
      inboxCount={summary?.total ?? null}
      workspaceSwitcher={
        <OrganizationSwitcher organizations={organizations} value={orgId} onChange={setOrgId} ariaLabel="切换公司" />
      }
      headerActions={
        <button
          type="button"
          className="icon-button"
          title="刷新队列"
          aria-label="刷新队列"
          onClick={() => void loadInbox(orgId)}
        >
          <Icon name="refresh" size={15} />
        </button>
      }
    >
      <main className="content">
        <PageHeader
          eyebrow="MANAGEMENT BY EXCEPTION"
          title="需我处理"
          detail="正常流程全自动推进；只有需要你拍板的计划确认、高风险审批、异常重试与评估通过的新技能才会出现在这里，支持原地一键解决。"
        />

        <Notices
          error={error || orgsError}
          notice={notice}
          onClearError={() => setError("")}
          onClearNotice={() => setNotice("")}
        />

        {summary && !summary.is_complete && (
          <div className="alert warning" style={{ marginBottom: 16 }}>
            <span>部分事项来源达到单类上限（{summary.truncated_sources.join("、")}），优先展示高危与最新事项。</span>
          </div>
        )}

        <section className="panel-card">
          <div className="panel-heading">
            <div>
              <h2>待你拍板</h2>
              <p>{summary ? `${summary.total} 项待处理` : "同步中…"}</p>
            </div>
            <Link className="text-button" href={`/?orgId=${encodeURIComponent(orgId)}`}>
              返回指挥台 →
            </Link>
          </div>

          {loading ? (
            <div className="empty-state">正在汇总需要介入的事项…</div>
          ) : items.length === 0 ? (
            <div className="empty-state">
              组织运行平稳，当前没有需要你介入的事项。所有已启动目标都在后台自动推进中。
            </div>
          ) : (
            <div className="inbox-list">
              {items.map((item) => {
                const isBusy = busyId === item.id;
                return (
                  <article className="inbox-item" key={item.id}>
                    <span className={`priority-dot ${item.priority}`} aria-hidden="true" />
                    <div className="inbox-main">
                      <div className="inbox-meta">
                        <span>{kindLabels[item.kind] || item.kind}</span>
                        <span>{new Date(item.occurred_at).toLocaleString()}</span>
                      </div>
                      <h3>{item.title}</h3>
                      <p>{item.description}</p>
                    </div>
                    <div className="inbox-card-actions">
                      <StatusBadge
                        status={item.priority}
                        label={priorityLabels[item.priority] || item.priority}
                        tone={item.priority === "low" ? "neutral" : undefined}
                      />

                      {item.kind === "plan_approval" && item.reference_id && item.content_hash && (
                        <button
                          type="button"
                          className="primary-button compact"
                          disabled={isBusy}
                          onClick={() =>
                            void runInline(
                              item.id,
                              async () => {
                                await postJson(
                                  `/organizations/${orgId}/plans/${item.reference_id}/approve-and-apply`,
                                  { expected_content_hash: item.content_hash },
                                );
                              },
                              `计划「${item.title}」已确认并启动自动执行`,
                            )
                          }
                        >
                          {isBusy ? "启动中…" : "确认并执行"}
                        </button>
                      )}

                      {item.kind === "execution_approval" && item.task_id && item.run_id && (
                        <>
                          <button
                            type="button"
                            className="primary-button compact"
                            disabled={isBusy}
                            onClick={() =>
                              void runInline(
                                item.id,
                                async () => {
                                  await postJson(
                                    `/organizations/${orgId}/tasks/${item.task_id}/execution-runs/${item.run_id}/approval`,
                                    { approved: true, reason: "待办中心一键批准高风险执行" },
                                  );
                                },
                                `已批准执行「${item.title}」`,
                              )
                            }
                          >
                            {isBusy ? "处理中…" : "批准执行"}
                          </button>
                          <button
                            type="button"
                            className="secondary-button compact danger-outline"
                            disabled={isBusy}
                            onClick={() =>
                              void runInline(
                                item.id,
                                async () => {
                                  await postJson(
                                    `/organizations/${orgId}/tasks/${item.task_id}/execution-runs/${item.run_id}/approval`,
                                    { approved: false, reason: "待办中心拒绝高风险执行" },
                                  );
                                },
                                `已拒绝执行「${item.title}」`,
                              )
                            }
                          >
                            拒绝
                          </button>
                        </>
                      )}

                      {item.kind === "tool_approval" && item.reference_id && (
                        <>
                          <button
                            type="button"
                            className="primary-button compact"
                            disabled={isBusy}
                            onClick={() =>
                              void runInline(
                                item.id,
                                async () => {
                                  await postJson(
                                    `/organizations/${orgId}/tool-calls/${item.reference_id}/approval`,
                                    { approved: true, reason: "待办中心批准工具调用" },
                                  );
                                },
                                `已批准工具调用「${item.title}」`,
                              )
                            }
                          >
                            {isBusy ? "处理中…" : "批准调用"}
                          </button>
                          <button
                            type="button"
                            className="secondary-button compact danger-outline"
                            disabled={isBusy}
                            onClick={() =>
                              void runInline(
                                item.id,
                                async () => {
                                  await postJson(
                                    `/organizations/${orgId}/tool-calls/${item.reference_id}/approval`,
                                    { approved: false, reason: "待办中心拒绝工具调用" },
                                  );
                                },
                                `已拒绝工具调用「${item.title}」`,
                              )
                            }
                          >
                            拒绝
                          </button>
                        </>
                      )}

                      {item.kind === "failed_run" && item.run_id && (
                        <button
                          type="button"
                          className="primary-button compact"
                          disabled={isBusy}
                          onClick={() =>
                            void runInline(
                              item.id,
                              async () => {
                                await postJson(
                                  `/organizations/${orgId}/execution-runs/${item.run_id}/retry`,
                                  { reason: "待办中心一键重试失败运行" },
                                );
                              },
                              `已重新排队执行「${item.title}」`,
                            )
                          }
                        >
                          {isBusy ? "重试中…" : "立即重试"}
                        </button>
                      )}

                      {item.kind === "attention_task" && item.task_id && (
                        <button
                          type="button"
                          className="primary-button compact"
                          disabled={isBusy}
                          onClick={() =>
                            void runInline(
                              item.id,
                              async () => {
                                await postJson(
                                  `/organizations/${orgId}/tasks/${item.task_id}/execution-runs`,
                                  { idempotency_key: crypto.randomUUID() },
                                );
                              },
                              `已重新启动任务「${item.title}」`,
                            )
                          }
                        >
                          {isBusy ? "启动中…" : "重新执行"}
                        </button>
                      )}

                      {item.kind === "review_task" && item.task_id && (
                        <>
                          <button
                            type="button"
                            className="primary-button compact"
                            disabled={isBusy}
                            onClick={() =>
                              void runInline(
                                item.id,
                                async () => {
                                  await postJson(`/organizations/${orgId}/tasks/${item.task_id}/accept`, {
                                    expected_status: "review",
                                    verify_agent_capabilities: true,
                                    promote_to_skill_candidate: true,
                                  });
                                },
                                `已验收通过「${item.title}」并自动唤醒后续环节`,
                              )
                            }
                          >
                            {isBusy ? "提交中…" : "一键通过"}
                          </button>
                          <button
                            type="button"
                            className="secondary-button compact"
                            onClick={() => {
                              setReviewTaskId(item.task_id || "");
                              setReviewTaskTitle(item.title);
                            }}
                          >
                            检视交付物
                          </button>
                        </>
                      )}

                      {item.kind === "skill_ready_to_enable" && item.reference_id && (
                        <button
                          type="button"
                          className="primary-button compact"
                          disabled={isBusy}
                          onClick={() =>
                            void runInline(
                              item.id,
                              async () => {
                                await postJson(
                                  `/organizations/${orgId}/skill-candidates/${item.reference_id}/one-click-enable`,
                                  { channel: "stable" },
                                );
                              },
                              `新技能「${item.title}」已启用并发布到 stable 通道`,
                            )
                          }
                        >
                          {isBusy ? "启用中…" : "一键启用技能"}
                        </button>
                      )}

                      {item.kind === "recovery_required" && (
                        <Link
                          className="primary-button compact"
                          href={`/settings?orgId=${encodeURIComponent(orgId)}&tab=recovery&recoveryCaseId=${encodeURIComponent(item.reference_id || "")}`}
                        >
                          核实恢复 →
                        </Link>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </main>

      <SideDrawer
        open={Boolean(reviewTaskId)}
        onClose={() => setReviewTaskId("")}
        size="md"
        eyebrow="DELIVERABLE REVIEW"
        title={reviewTaskTitle || "验收交付物"}
        subtitle="核对交付物与自动沉淀的经验，通过或提出修改意见自动重跑。"
      >
        {reviewTaskId && (
          <TaskAcceptancePanel
            organizationId={orgId}
            taskId={reviewTaskId}
            onCompleted={async (msg) => {
              setReviewTaskId("");
              setNotice(msg);
              await loadInbox(orgId, true);
            }}
          />
        )}
      </SideDrawer>
    </WorkbenchShell>
  );
}
