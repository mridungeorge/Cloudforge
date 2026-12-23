"use client";
// Security checks this design accepts. Each needs a written reason, kept in the design itself
// and listed in the blueprint and the validation report.
import { useState } from "react";
import type { Op } from "@/lib/api";
import type { CloudForgeIR } from "@/lib/ir";

export function Suppressions({
  ir,
  onOps,
  onClose,
}: {
  ir: CloudForgeIR;
  onOps: (ops: Op[]) => void;
  onClose: () => void;
}) {
  const [check, setCheck] = useState("");
  const [reason, setReason] = useState("");
  const listed = ir.suppressions ?? [];
  return (
    <section aria-label="Accepted risks" className="border-b bg-white px-3 py-2 text-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">Accepted risks</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="text-xs text-slate-600">
        A failed export names the security check, for example CKV_AWS_18 or AWS-0107. Adding it here
        accepts that risk for this design, with your reason on record.
      </p>
      <ul className="my-2 space-y-1">
        {listed.map((s) => (
          <li key={s.check} className="flex items-start gap-2">
            <code>{s.check}</code>
            <span className="flex-1">{s.reason}</span>
            <button className="btn" onClick={() => onOps([{ op: "unsuppress_check", check: s.check }])}>
              Remove {s.check}
            </button>
          </li>
        ))}
        {listed.length === 0 && <li className="text-slate-500">None.</li>}
      </ul>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          onOps([{ op: "suppress_check", check: check.trim(), reason: reason.trim() }]);
          setCheck("");
          setReason("");
        }}
      >
        <label>
          Check id
          <input
            className="block rounded border px-2 py-1"
            required
            pattern="\s*(CKV2?_[A-Z]+_[0-9]+|(AVD-)?(AWS|AZU|GCP)-[0-9]+)\s*"
            value={check}
            onChange={(e) => setCheck(e.target.value)}
          />
        </label>
        <label className="flex-1">
          Reason (at least 20 characters)
          <input
            className="block w-full rounded border px-2 py-1"
            required
            minLength={20}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <button className="btn" type="submit">
          Accept this risk
        </button>
      </form>
    </section>
  );
}
