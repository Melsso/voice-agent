import { useEffect, useRef, type ReactNode } from "react";

import type { ChatItem, Line } from "../hooks/useAgent";
import type { ActionStatus, EffectValue } from "../lib/protocol";
import { scrub } from "../lib/text";

const TAG_STYLE: Record<EffectValue | "reply", string> = {
  observe: "text-gray-400",
  edit: "text-blue-400",
  commit: "text-amber-400",
  destructive: "text-red-400",
  reply: "text-emerald-400",
};

const STATUS_GLYPH: Record<ActionStatus, string> = {
  started: "…",
  done: "✓",
  aborted: "↩",
  error: "✗",
};

const METRIC_HELP =
  "model: time from the model starting until this step appeared (first token for a reply, the whole generation for a tool call). " +
  "action: the browser action itself. " +
  "confirm: spoken read-back plus the stop window before a save or delete.";

type Props = {
  items: ChatItem[];
  children?: ReactNode;
};

function formatMs(ms: number): string {
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

function LineRow({ line }: { line: Line }) {
  const main =
    scrub(line.text || line.summary || "") ||
    (line.status === "started" ? "…" : "");
  const note =
    line.text &&
    line.summary &&
    (line.status !== "done" || line.tool === "commit")
      ? scrub(line.summary)
      : null;
  const action =
    line.toolMs === undefined
      ? null
      : Math.max(0, line.toolMs - (line.confirmMs ?? 0));
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_6rem] gap-3">
      <div className="min-w-0">
        <p className="break-words whitespace-pre-wrap">{main}</p>
        {note && <p className="mt-0.5 text-xs text-gray-500">{note}</p>}
      </div>
      <div
        className="text-right font-mono text-[10px] leading-4 text-gray-500 tabular-nums"
        title={METRIC_HELP}
      >
        <span className={`block ${TAG_STYLE[line.effect]}`}>
          {STATUS_GLYPH[line.status]} {line.tool}
        </span>
        {line.waitMs !== null && (
          <span className="block">model {formatMs(line.waitMs)}</span>
        )}
        {action !== null && (
          <span className="block">action {formatMs(action)}</span>
        )}
        {line.confirmMs ? (
          <span className="block">confirm {formatMs(line.confirmMs)}</span>
        ) : null}
      </div>
    </li>
  );
}

export default function Panel({ items, children }: Props) {
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [items]);

  return (
    <aside className="flex min-h-0 w-96 shrink-0 flex-col rounded-xl border border-gray-800 bg-gray-900 xl:w-[28rem]">
      <div className="border-b border-gray-800 px-4 py-3">
        <h2 className="text-sm font-semibold">Conversation and actions</h2>
        <p className="mt-0.5 text-xs text-gray-500">
          Right of each step: tool, then model, action and confirm time.
        </p>
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        {items.length === 0 && (
          <p className="mt-6 text-center text-sm text-gray-500">
            Try: create a contact Ada Lovelace with email ada@example.com
          </p>
        )}
        {items.map((item) => {
          switch (item.kind) {
            case "user":
              return (
                <div key={item.id} className="flex justify-end">
                  <div className="max-w-[90%] rounded-xl bg-blue-600 px-3 py-2 text-sm whitespace-pre-wrap">
                    {item.text}
                  </div>
                </div>
              );
            case "agent":
              return (
                <div
                  key={item.id}
                  className="rounded-xl bg-gray-800 px-3 py-2 text-sm"
                >
                  <ul className="space-y-2">
                    {item.lines.map((line) => (
                      <LineRow key={line.id} line={line} />
                    ))}
                  </ul>
                </div>
              );
          }
        })}
        <div ref={endRef} />
      </div>

      {children}
    </aside>
  );
}
