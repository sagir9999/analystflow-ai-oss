"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, MessageSquarePlus, RefreshCw, Send, ShieldAlert } from "lucide-react";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/state-views";
import { StatusLabel } from "@/components/ui/status-label";
import { aiApi, resolveIdempotencyKeyForPayload } from "@/lib/api/ai-client";
import { ApiClientError } from "@/lib/api/client";
import { queryKeys } from "@/lib/query/keys";
import type {
  ConversationResponse,
  DataClassification,
  MessageSubmissionResponse,
} from "@/types/ai";

export interface ConversationPanelProps {
  readonly projectId: string;
  readonly userId: string | null;
  readonly workspaceId: string | null;
  readonly selectedWorkflowId: string | null;
  readonly onUsageUpdated?: () => void;
}

function formatError(err: unknown): { code: string | null; message: string } {
  if (err instanceof ApiClientError) {
    return { code: err.code, message: err.detail };
  }
  return { code: null, message: "Unexpected error communicating with the AI conversation API." };
}

export function ConversationPanel({
  projectId,
  userId,
  workspaceId,
  selectedWorkflowId,
  onUsageUpdated,
}: ConversationPanelProps) {
  const queryClient = useQueryClient();
  const [selectedConversationId, setSelectedConversationId] = useState<string | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [messageContent, setMessageContent] = useState("");
  const [classification, setClassification] = useState<DataClassification>("internal");
  const [containsPii, setContainsPii] = useState(false);
  const [actionError, setActionError] = useState<{ code: string | null; message: string } | null>(
    null,
  );
  const [lastSubmission, setLastSubmission] = useState<MessageSubmissionResponse | null>(null);
  const createIdemRef = useRef<{ fingerprint: string; key: string } | null>(null);
  const msgIdemRef = useRef<{ fingerprint: string; key: string } | null>(null);

  const conversationsQuery = useQuery({
    queryKey: queryKeys.conversations.list(userId, workspaceId, projectId, null, 20),
    queryFn: ({ signal }) => aiApi.listConversations(projectId, { limit: 20, signal }),
    enabled: Boolean(userId && workspaceId && projectId),
  });

  const conversations = conversationsQuery.data?.items ?? [];
  const activeConversationId =
    selectedConversationId && conversations.some((c) => c.id === selectedConversationId)
      ? selectedConversationId
      : (conversations[0]?.id ?? null);

  const detailQuery = useQuery({
    queryKey: activeConversationId
      ? queryKeys.conversations.detail(userId, workspaceId, activeConversationId)
      : ["conversations", "detail", "none"],
    queryFn: ({ signal }) => aiApi.getConversation(activeConversationId!, signal),
    enabled: Boolean(userId && workspaceId && activeConversationId),
  });

  const activeConversation: ConversationResponse | null =
    detailQuery.data ?? conversations.find((c) => c.id === activeConversationId) ?? null;

  const messagesQuery = useQuery({
    queryKey: activeConversationId
      ? queryKeys.conversations.messages(userId, workspaceId, activeConversationId)
      : ["conversations", "messages", "none"],
    queryFn: ({ signal }) => aiApi.listMessages(activeConversationId!, { limit: 50, signal }),
    enabled: Boolean(userId && workspaceId && activeConversationId),
  });

  const createConversationMutation = useMutation({
    mutationFn: async (title: string) => {
      const payload = {
        title,
        workflow_id: selectedWorkflowId || null,
      };
      const fp = JSON.stringify({ projectId, payload });
      createIdemRef.current = resolveIdempotencyKeyForPayload(createIdemRef.current, fp);
      return aiApi.createConversation(projectId, payload, createIdemRef.current.key);
    },
    onSuccess: async (created) => {
      createIdemRef.current = null;
      setActionError(null);
      setNewTitle("");
      setSelectedConversationId(created.id);
      await queryClient.invalidateQueries({
        queryKey: queryKeys.conversations.list(userId, workspaceId, projectId, null, 20),
      });
    },
    onError: (err) => {
      setActionError(formatError(err));
    },
  });

  const submitMessageMutation = useMutation({
    mutationFn: async () => {
      if (!activeConversation) throw new Error("No conversation selected.");
      const payload = {
        content: messageContent.trim(),
        expected_row_version: activeConversation.row_version,
        classification,
        contains_pii_flag: containsPii,
      };
      const fp = JSON.stringify({ conversationId: activeConversation.id, payload });
      msgIdemRef.current = resolveIdempotencyKeyForPayload(msgIdemRef.current, fp);
      return aiApi.submitMessage(activeConversation.id, payload, msgIdemRef.current.key);
    },
    onSuccess: async (result) => {
      msgIdemRef.current = null;
      setActionError(null);
      setMessageContent("");
      setLastSubmission(result);
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.conversations.detail(userId, workspaceId, result.conversation.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.conversations.messages(userId, workspaceId, result.conversation.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.conversations.list(userId, workspaceId, projectId, null, 20),
        }),
      ]);
      onUsageUpdated?.();
    },
    onError: (err) => {
      setActionError(formatError(err));
    },
  });

  const handleReloadConversation = async () => {
    setActionError(null);
    await Promise.all([
      conversationsQuery.refetch(),
      activeConversationId ? detailQuery.refetch() : Promise.resolve(),
      activeConversationId ? messagesQuery.refetch() : Promise.resolve(),
    ]);
  };

  const messages = messagesQuery.data?.items ?? [];

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="flex items-center gap-2 text-base font-semibold text-[var(--color-text-primary)]">
            <Bot aria-hidden="true" className="h-4 w-4 text-[var(--color-accent-ai-text)]" />
            <span>Analyst Conversation</span>
          </h2>
          <p className="text-xs text-[var(--color-text-secondary)]">
            Project-scoped persistent thread using the deterministic mock AI gateway.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusLabel tone="ai" label="Mock Provider Only" />
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => void handleReloadConversation()}
            aria-label="Reload conversations"
          >
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Reload</span>
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <form
          className="flex flex-col gap-2 sm:flex-row"
          onSubmit={(e) => {
            e.preventDefault();
            const trimmed = newTitle.trim();
            if (!trimmed) return;
            createConversationMutation.mutate(trimmed);
          }}
        >
          <label htmlFor="new-conversation-title" className="sr-only">
            New conversation title
          </label>
          <input
            id="new-conversation-title"
            type="text"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="New conversation title (e.g., Q4 Revenue Scoping)"
            maxLength={200}
            className="min-w-0 flex-1 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] px-3 py-2 text-sm text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)]"
          />
          <Button
            type="submit"
            variant="secondary"
            size="sm"
            disabled={!newTitle.trim() || createConversationMutation.isPending}
          >
            <MessageSquarePlus aria-hidden="true" className="h-3.5 w-3.5" />
            <span>
              {createConversationMutation.isPending ? "Creating..." : "New Conversation"}
            </span>
          </Button>
        </form>

        {conversationsQuery.isPending ? (
          <LoadingState
            label="Loading conversations"
            detail="Fetching project-scoped threads from GET /api/v1/projects/{id}/conversations."
          />
        ) : conversationsQuery.isError ? (
          <ErrorState
            title="Unable to load conversations"
            message={formatError(conversationsQuery.error).message}
            onRetry={() => void conversationsQuery.refetch()}
          />
        ) : conversations.length === 0 ? (
          <div className="rounded-lg border border-dashed border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-4 text-center text-xs text-[var(--color-text-secondary)]">
            No conversations yet. Create a conversation above to start scoping your analytical
            objective with the mock provider.
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2" role="tablist" aria-label="Project conversations">
              {conversations.map((conv) => {
                const active = conv.id === activeConversation?.id;
                return (
                  <button
                    key={conv.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => {
                      setSelectedConversationId(conv.id);
                      setActionError(null);
                      setLastSubmission(null);
                    }}
                    className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] ${
                      active
                        ? "border-[var(--color-accent-primary)]/50 bg-[var(--color-interactive-active)] text-[var(--color-text-primary)]"
                        : "border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] text-[var(--color-text-secondary)] hover:bg-[var(--color-interactive-hover)]"
                    }`}
                  >
                    {conv.title}{" "}
                    <span className="font-mono text-[10px] text-[var(--color-text-muted)]">
                      v{conv.row_version}
                    </span>
                  </button>
                );
              })}
            </div>

            {activeConversation ? (
              <div className="space-y-3 rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-inset)] p-3">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border-subtle)] pb-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium text-[var(--color-text-primary)]">
                      {activeConversation.title}
                    </span>
                    <StatusLabel
                      tone={activeConversation.status === "active" ? "info" : "neutral"}
                      label={activeConversation.status}
                    />
                    <span className="font-mono text-[11px] text-[var(--color-text-muted)]">
                      row_version v{activeConversation.row_version}
                    </span>
                  </div>
                </div>

                <div
                  aria-live="polite"
                  className="max-h-72 space-y-2.5 overflow-y-auto pr-1"
                >
                  {messagesQuery.isPending ? (
                    <p className="text-xs text-[var(--color-text-muted)]">Loading messages...</p>
                  ) : messagesQuery.isError ? (
                    <ErrorState
                      title="Unable to load messages"
                      message={formatError(messagesQuery.error).message}
                      onRetry={() => void messagesQuery.refetch()}
                    />
                  ) : messages.length === 0 ? (
                    <p className="text-xs text-[var(--color-text-muted)]">
                      No messages in this conversation yet. Messages are classified and screened by
                      the backend privacy gateway before invoking the mock provider.
                    </p>
                  ) : (
                    messages.map((msg) => (
                      <article
                        key={msg.id}
                        className={`rounded-lg border p-3 text-xs ${
                          msg.role === "assistant"
                            ? "border-[var(--color-accent-ai)]/35 bg-[var(--color-accent-ai)]/8"
                            : "border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)]"
                        }`}
                      >
                        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-semibold uppercase text-[var(--color-text-primary)]">
                              {msg.role}
                            </span>
                            <span className="font-mono text-[10px] text-[var(--color-text-muted)]">
                              #{msg.sequence_number}
                            </span>
                            {msg.is_mock ? <StatusLabel tone="ai" label="Mock AI" /> : null}
                            {msg.trust_level === "untrusted" ? (
                              <StatusLabel tone="warning" label="Untrusted Proposal" />
                            ) : (
                              <StatusLabel tone="info" label="System Notice" />
                            )}
                            {msg.contains_pii_flag ? (
                              <StatusLabel tone="critical" label="PII Flagged" />
                            ) : null}
                          </div>
                          <span className="font-mono text-[10px] text-[var(--color-text-muted)]">
                            {msg.classification}
                          </span>
                        </div>
                        <p className="whitespace-pre-wrap break-words text-[var(--color-text-primary)]">
                          {msg.content}
                        </p>
                        {msg.governance_notice ? (
                          <p className="mt-1.5 border-t border-[var(--color-border-subtle)] pt-1.5 text-[11px] text-[var(--color-text-muted)]">
                            {msg.governance_notice}
                          </p>
                        ) : null}
                      </article>
                    ))
                  )}
                </div>

                {lastSubmission ? (
                  <div className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-3 py-2 text-[11px] text-[var(--color-text-secondary)]">
                    Last call: <span className="font-mono">{lastSubmission.usage.provider}</span> /{" "}
                    <span className="font-mono">{lastSubmission.usage.model}</span> (mock:{" "}
                    {String(lastSubmission.usage.is_mock)}) • tokens:{" "}
                    {lastSubmission.usage.input_tokens} in / {lastSubmission.usage.output_tokens}{" "}
                    out • actual USD:{" "}
                    <span className="font-mono">${lastSubmission.usage.actual_usd}</span> • slot
                    released: {String(lastSubmission.usage.slot_released)}
                  </div>
                ) : null}

                {actionError ? (
                  <div
                    role="alert"
                    className="space-y-2 rounded-md border border-[var(--color-status-critical)]/45 bg-[var(--color-status-critical)]/10 p-3 text-xs text-[var(--color-status-critical-text)]"
                  >
                    <div className="flex items-start gap-2">
                      <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                      <div className="space-y-1">
                        <p className="font-semibold">
                          {actionError.code ?? "REQUEST_FAILED"}
                        </p>
                        <p>{actionError.message}</p>
                      </div>
                    </div>
                    {actionError.code === "STALE_VERSION_CONFLICT" ||
                    actionError.code === "CONFLICT" ? (
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        onClick={() => void handleReloadConversation()}
                      >
                        Reload Latest Conversation
                      </Button>
                    ) : null}
                  </div>
                ) : null}

                <form
                  className="space-y-2.5 border-t border-[var(--color-border-subtle)] pt-3"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!messageContent.trim() || activeConversation.status !== "active") return;
                    submitMessageMutation.mutate();
                  }}
                >
                  <label
                    htmlFor="ai-message-input"
                    className="block text-xs font-medium text-[var(--color-text-secondary)]"
                  >
                    Message (no raw dataset rows or credentials)
                  </label>
                  <textarea
                    id="ai-message-input"
                    rows={3}
                    value={messageContent}
                    onChange={(e) => setMessageContent(e.target.value)}
                    disabled={activeConversation.status !== "active"}
                    placeholder="Ask about scoping, metrics, or draft analytical methodology..."
                    className="w-full rounded-lg border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-3 py-2 text-sm text-[var(--color-text-primary)] placeholder:text-[var(--color-text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--color-focus-ring)] disabled:opacity-60"
                  />
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-3 text-xs">
                      <label className="flex items-center gap-1.5 text-[var(--color-text-secondary)]">
                        <span>Classification</span>
                        <select
                          aria-label="Message data classification"
                          value={classification}
                          onChange={(e) => setClassification(e.target.value as DataClassification)}
                          className="rounded-md border border-[var(--color-border-subtle)] bg-[var(--color-bg-surface)] px-2 py-1 text-xs text-[var(--color-text-primary)]"
                        >
                          <option value="public">public</option>
                          <option value="internal">internal</option>
                          <option value="confidential">confidential</option>
                          <option value="restricted">restricted</option>
                        </select>
                      </label>
                      <label className="flex items-center gap-1.5 text-[var(--color-text-secondary)]">
                        <input
                          type="checkbox"
                          checked={containsPii}
                          onChange={(e) => setContainsPii(e.target.checked)}
                          className="rounded border-[var(--color-border-subtle)]"
                        />
                        <span>Contains PII</span>
                      </label>
                    </div>
                    <Button
                      type="submit"
                      variant="primary"
                      size="sm"
                      disabled={
                        !messageContent.trim() ||
                        activeConversation.status !== "active" ||
                        submitMessageMutation.isPending
                      }
                    >
                      <Send aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>{submitMessageMutation.isPending ? "Sending..." : "Send Message"}</span>
                    </Button>
                  </div>
                </form>
              </div>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
