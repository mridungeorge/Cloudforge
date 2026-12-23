"use client";

import { useCallback, useEffect, useState } from "react";
import { api, type Approval, type Comment } from "@/lib/api";
import type { IrNode } from "@/lib/ir";

/** What the team says about this design, and who approved this exact version. */
export function Review({
  projectId,
  version,
  nodes,
  selected,
  onSelect,
  onClose,
}: {
  projectId: string;
  version: number;
  nodes: IrNode[];
  selected: string | null;
  onSelect: (id: string) => void;
  onClose: () => void;
}) {
  const [comments, setComments] = useState<Comment[] | null>(null);
  const [approval, setApproval] = useState<Approval | null>(null);
  const [text, setText] = useState("");
  const [about, setAbout] = useState(selected ?? "");
  const [showResolved, setShowResolved] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => setAbout(selected ?? ""), [selected]);

  const run = useCallback(async (task: () => Promise<void>) => {
    setError("");
    try {
      await task();
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    run(async () => setComments(await api.comments(projectId)));
  }, [projectId, run]);
  useEffect(() => {
    run(async () => setApproval(await api.approval(projectId)));
  }, [projectId, version, run]);

  const name = (id: string) => nodes.find((n) => n.id === id)?.name ?? `${id} (removed)`;
  const open = (comments ?? []).filter((c) => !c.resolved);
  const shown = showResolved ? (comments ?? []) : open;
  const resolved = (comments ?? []).length - open.length;

  return (
    <section aria-label="Review" className="max-h-[55vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Review with your team</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <p role="alert" className="my-1 text-red-700">{error}</p>}
      <div className="grid gap-6 py-2 md:grid-cols-[2fr_1fr]">
        <div>
          <h3 className="font-medium">Comments</h3>
          <form
            className="my-2 space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                setComments(await api.addComment(projectId, text, about || null));
                setText("");
              });
            }}
          >
            <textarea
              aria-label="Comment"
              className="field min-h-16"
              maxLength={2000}
              required
              placeholder="Ask a question or suggest a change"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex items-center gap-2">
                About
                <select className="field w-auto" value={about} onChange={(e) => setAbout(e.target.value)}>
                  <option value="">The whole design</option>
                  {nodes.map((n) => (
                    <option key={n.id} value={n.id}>{n.name}</option>
                  ))}
                </select>
              </label>
              <button className="btn-primary" disabled={!text.trim()}>
                Add comment
              </button>
            </div>
          </form>
          {comments && shown.length === 0 && <p className="text-slate-600">No open comments.</p>}
          <ul className="divide-y divide-slate-200">
            {shown.map((c) => (
              <li key={c.id} className="py-2">
                <p className="text-xs text-slate-600">
                  {c.author ?? "A former member"}, {new Date(c.created_at).toLocaleString()}, about{" "}
                  {c.node_id ? (
                    <button type="button" className="underline" onClick={() => onSelect(c.node_id!)}>
                      {name(c.node_id)}
                    </button>
                  ) : (
                    "the whole design"
                  )}
                  {c.resolved && ", resolved"}
                </p>
                <p className="break-words whitespace-pre-wrap">{c.text}</p>
                <button
                  type="button"
                  className="btn mt-1 text-xs"
                  onClick={() => run(async () => setComments(await api.resolveComment(projectId, c.id, !c.resolved)))}
                >
                  {c.resolved ? "Open again" : "Resolve"}
                </button>
              </li>
            ))}
          </ul>
          {resolved > 0 && (
            <button type="button" className="btn mt-2" onClick={() => setShowResolved(!showResolved)}>
              {showResolved ? "Hide resolved" : `Show ${resolved} resolved`}
            </button>
          )}
        </div>
        <div>
          <h3 className="font-medium">Approval of version {version}</h3>
          {approval && (
            <div className="space-y-2 py-2">
              <p role="status">
                {approval.approved_by.length > 0
                  ? `Approved by ${approval.approved_by.join(", ")}.`
                  : approval.required
                    ? "Not approved yet, so it cannot be exported."
                    : "Not approved. That is fine: this design does not require it."}
              </p>
              <button
                type="button"
                className="btn"
                onClick={() => run(async () => setApproval(await api.approve(projectId, version)))}
              >
                Approve version {version}
              </button>
              <p className="text-xs text-slate-600">
                {approval.made_by ? `${approval.made_by} made this version, so someone else approves it. ` : ""}
                Any change to the design needs a new approval.
              </p>
              <label className="flex items-start gap-2">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={approval.required}
                  onChange={(e) => {
                    const required = e.target.checked;
                    setApproval({ ...approval, required });
                    run(async () => {
                      try {
                        setApproval(await api.requireApproval(projectId, required));
                      } catch (failed) {
                        setApproval(approval);
                        throw failed;
                      }
                    });
                  }}
                />
                Require an approval before export (owners only)
              </label>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
