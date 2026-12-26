import type { FormEvent } from "react";
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUp,
  ArrowUpRight,
  BookMarked,
  Loader2,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";

import { askSatim } from "../api/client";
import type { AskCitation, AskResponse } from "../api/types";
import { AskSatimMark } from "./BrandMarks";
import { SoftBlurIn } from "./ui/SoftBlurIn";

interface AskSatimDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  onSelectMerchant?: (merchantId: string) => void;
}

interface ConversationTurn {
  id: number;
  question: string;
  response: AskResponse;
}

const STARTER_PROMPTS: string[] = [
  "Why was MER-2729 flagged?",
  "What is the forecast for MER-6060?",
  "Which merchants are at risk?",
  "Why was hybrid_engine selected?",
];

const MERCHANT_CITATION_RE = /\b(MER-[A-Za-z0-9_]+)\b/i;

function extractCitationMerchantId(citation: AskCitation): string | null {
  const fromRef = citation.ref.match(MERCHANT_CITATION_RE);
  if (fromRef) return fromRef[1].toUpperCase();
  const fromLabel = citation.label.match(MERCHANT_CITATION_RE);
  return fromLabel ? fromLabel[1].toUpperCase() : null;
}

export function AskSatimDrawer({ isOpen, onClose, onSelectMerchant }: AskSatimDrawerProps) {
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  const submitQuestion = useCallback(
    async (rawQuestion: string) => {
      const cleaned = rawQuestion.trim();
      if (!cleaned || submitting) return;
      setSubmitting(true);
      setError(null);
      try {
        const res = await askSatim(cleaned);
        setTurns((prev) => [
          ...prev,
          {
            id: Date.now() + prev.length,
            question: cleaned,
            response: res,
          },
        ]);
        setDraft("");
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Could not process operational question."
        );
      } finally {
        setSubmitting(false);
      }
    },
    [submitting]
  );

  const handleFormSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submitQuestion(draft);
  };

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end print:hidden"
      role="dialog"
      aria-modal="true"
      aria-label="Ask SATIM"
    >
      <div
        className="animate-backdrop-enter fixed inset-0 bg-[#0B0D12]/45 backdrop-blur-sm"
        onClick={onClose}
      />

      <div className="animate-drawer-enter relative z-10 flex h-full w-full max-w-lg flex-col overflow-hidden rounded-l-[24px] border-l border-[var(--border-hairline)] bg-[var(--bg-subtle)] shadow-drawer">
        {/* Frosted Drawer Header with Ask SATIM AI Logo */}
        <div
          className="flex items-start justify-between gap-3 border-b border-[var(--border-hairline)] px-6 py-4 backdrop-blur-xl"
          style={{ backgroundColor: "var(--header-glass)" }}
        >
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <AskSatimMark className="h-9 w-9" />
              <h2 className="motion-blur-diagonal text-lg font-bold tracking-tight text-[var(--text-primary)]">
                Ask SATIM
              </h2>
              <span className="inline-flex items-center gap-1 rounded-full border border-[#BBF7D0] bg-[#DCFCE7] px-2.5 py-0.5 text-[10px] font-bold text-[#15803D] dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                Grounded · Zero External Calls
              </span>
            </div>
            <p className="mt-1.5 text-[11px] font-medium text-[var(--text-muted)]">
              100% Grounded · Live Artifacts Only — every metric cites the SATIM Pulse API.
            </p>
          </div>

          <div className="flex items-center gap-1.5">
            {turns.length > 0 ? (
              <button
                type="button"
                onClick={() => {
                  setTurns([]);
                  setError(null);
                }}
                aria-label="Clear conversation"
                className="satim-btn-ghost h-8 w-8"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : null}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close assistant"
              className="satim-btn-ghost h-8 w-8"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Conversation Body */}
        <div className="flex-1 space-y-4 overflow-y-auto px-6 py-6">
          {error ? (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-2xl border border-[#F9BEC5] bg-[#FFE2E5] px-4 py-3 text-xs text-[#9E111E] dark:border-rose-500/30 dark:bg-rose-500/15 dark:text-rose-300"
            >
              <AlertTriangle
                className="mt-0.5 h-4 w-4 shrink-0 text-[var(--brand-crimson)]"
                aria-hidden="true"
              />
              <div className="flex-1">
                <p className="font-bold">Request rejected</p>
                <p className="mt-0.5">{error}</p>
              </div>
              <button
                type="button"
                onClick={() => setError(null)}
                aria-label="Dismiss error"
                className="rounded-lg p-1 hover:bg-black/10 dark:hover:bg-white/10"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          ) : null}

          {turns.length === 0 ? (
            <div className="flex flex-col items-center justify-center pb-4 pt-6 text-center">
              <AskSatimMark className="h-16 w-16" />
              <h3 className="mt-4 text-xl font-bold tracking-tight text-[var(--text-primary)]">
                <SoftBlurIn delay={80}>Ask SATIM</SoftBlurIn>
              </h3>
              <p className="gd-text-blur-in mt-1.5 max-w-sm text-xs leading-relaxed text-[var(--text-muted)]">
                Ask in English, French, or Darija about any monitored merchant (e.g.{" "}
                <span className="font-mono font-bold text-[var(--brand-crimson)]">MER-2729</span> or{" "}
                <span className="font-mono font-bold text-[var(--brand-crimson)]">MER-6060</span>),
                open P1 incidents, forecasts, or detector benchmarks.
              </p>

              <div className="mt-6 grid w-full grid-cols-1 gap-2.5 sm:grid-cols-2">
                {STARTER_PROMPTS.map((prompt, idx) => (
                  <button
                    key={prompt}
                    type="button"
                    disabled={submitting}
                    onClick={() => void submitQuestion(prompt)}
                    className={`gd-glass-btn motion-blur-diagonal motion-delay-${idx + 1} group flex items-center justify-between rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-4 py-3.5 text-left text-xs font-semibold text-[var(--text-primary)] shadow-bento hover:border-[var(--brand-crimson)]/45 hover:shadow-bentoHover disabled:opacity-60`}
                  >
                    <span>{prompt}</span>
                    <ArrowUpRight
                      className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-colors group-hover:text-[var(--brand-crimson)]"
                      aria-hidden="true"
                    />
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="space-y-5">
              {turns.map((turn) => (
                <div key={turn.id} className="space-y-3">
                  {/* SATIM Crimson User Bubble */}
                  <div className="flex justify-end">
                    <div className="liquid-glass-pill max-w-[85%] rounded-2xl rounded-br-sm px-4 py-2.5 text-xs font-semibold text-white">
                      {turn.question}
                    </div>
                  </div>

                  {/* Floating Surface Assistant Card */}
                  <div className="motion-blur-vertical space-y-3.5 rounded-2xl rounded-bl-sm border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-4 text-xs shadow-bento">
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 font-bold text-[var(--brand-crimson)]">
                        <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                        SATIM Pulse Assistant
                      </span>
                      <span className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--text-muted)]">
                        {turn.response.intent}
                      </span>
                    </div>

                    <p className="gd-text-blur-in leading-relaxed text-[var(--text-primary)]">
                      {turn.response.answer}
                    </p>

                    {/* Structured Highlights */}
                    {turn.response.highlights.length > 0 ? (
                      <div className="flex flex-wrap gap-2 pt-0.5">
                        {turn.response.highlights.map((hl, idx) => (
                          <div
                            key={`${turn.id}-hl-${idx}`}
                            className="rounded-xl border border-[var(--brand-crimson)]/20 bg-[var(--brand-crimson-soft)]/70 px-3 py-2"
                          >
                            <p className="text-[10px] font-semibold text-[var(--text-muted)]">
                              {hl.label}
                            </p>
                            <p className="mt-0.5 text-xs font-bold text-[var(--text-primary)] tabular-nums">
                              {hl.value}
                            </p>
                          </div>
                        ))}
                      </div>
                    ) : null}

                    {/* Source Citations */}
                    {turn.response.citations.length > 0 ? (
                      <div className="border-t border-[var(--border-hairline)] pt-3">
                        <p className="mb-1.5 inline-flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                          <BookMarked className="h-3 w-3" aria-hidden="true" />
                          Verified Citations
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          {turn.response.citations.map((cite, idx) => {
                            const merId = extractCitationMerchantId(cite);
                            if (merId && onSelectMerchant) {
                              return (
                                <button
                                  key={`${turn.id}-cite-${idx}`}
                                  type="button"
                                  onClick={() => {
                                    onSelectMerchant(merId);
                                    onClose();
                                  }}
                                  className="gd-glass-btn inline-flex items-center gap-1 rounded-full border border-[var(--brand-crimson)]/25 bg-[var(--brand-crimson-soft)] px-3 py-1 text-[11px] font-bold text-[var(--brand-crimson-soft-text)] hover:opacity-90"
                                >
                                  <span>{cite.label}</span>
                                  <ArrowUpRight className="h-3 w-3" aria-hidden="true" />
                                </button>
                              );
                            }
                            return (
                              <span
                                key={`${turn.id}-cite-${idx}`}
                                className="inline-flex items-center rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-1 text-[11px] font-medium text-[var(--text-secondary)]"
                              >
                                {cite.label}
                              </span>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}

                    {/* Suggested Follow-ups */}
                    {turn.response.suggested_followups.length > 0 ? (
                      <div className="border-t border-[var(--border-hairline)] pt-3">
                        <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-[var(--text-muted)]">
                          Follow-up Queries
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          {turn.response.suggested_followups.map((followup) => (
                            <button
                              key={`${turn.id}-fu-${followup}`}
                              type="button"
                              disabled={submitting}
                              onClick={() => void submitQuestion(followup)}
                              className="gd-glass-btn rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-1 text-[11px] font-semibold text-[var(--text-primary)] hover:border-[var(--brand-crimson)] hover:text-[var(--brand-crimson)] disabled:opacity-60"
                            >
                              {followup}
                            </button>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          )}

          {submitting ? (
            <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-4 py-2 text-xs font-medium text-[var(--text-secondary)] shadow-sm">
              <Loader2
                className="h-3.5 w-3.5 animate-spin text-[var(--brand-crimson)]"
                aria-hidden="true"
              />
              <span>Querying live SATIM artifacts…</span>
            </div>
          ) : null}
        </div>

        {/* Floating Rounded Input Bar with Circular Crimson Send Button */}
        <form onSubmit={handleFormSubmit} className="p-4 pt-2">
          <div className="flex items-center gap-2 rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] py-2 pl-4 pr-2 shadow-bento transition-colors focus-within:border-[var(--brand-crimson)]">
            <input
              type="text"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              aria-label="Ask an operational question"
              placeholder="Ask anything about merchants, incidents, or forecasts…"
              disabled={submitting}
              maxLength={300}
              className="flex-1 bg-transparent text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
            />
            <button
              type="submit"
              disabled={submitting || draft.trim().length < 2}
              aria-label="Send question"
              className="satim-btn-primary h-8 w-8 shrink-0 rounded-full disabled:cursor-not-allowed disabled:opacity-35"
            >
              <ArrowUp className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
