"use client";

// Lab results pasted back from `./lab.sh results`; the next export puts them in the blueprint.
import { useCallback, useEffect, useState } from "react";
import { api, type LabRow } from "@/lib/api";

export function LabEvidence({ projectId, onClose }: { projectId: string; onClose: () => void }) {
  const [rows, setRows] = useState<LabRow[]>([]);
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(
    () => api.labEvidence(projectId).then(setRows, (e: Error) => setError(e.message)),
    [projectId],
  );
  useEffect(() => {
    void load();
  }, [load]);

  async function add() {
    setError("");
    setNote("");
    try {
      const added = await api.addLabEvidence(projectId, text);
      setText("");
      setNote(
        `Added ${added.added} result${added.added === 1 ? "" : "s"}` +
          (added.skipped ? `; ${added.skipped} other line${added.skipped === 1 ? " was" : "s were"} ignored.` : "."),
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function clear() {
    setError("");
    try {
      await api.clearLabEvidence(projectId);
      setNote("Lab test results removed.");
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <section
      aria-label="Lab test results"
      className="max-h-[60vh] overflow-y-auto border-b bg-white px-3 py-2 text-sm"
    >
      <div className="flex justify-between">
        <h2 className="font-semibold">Lab test results</h2>
        <button className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="my-1 text-slate-600">
        Run <code>./lab.sh results</code> in the lab folder of an exported bundle and paste the
        output here. Only result lines about this design are kept; the next export adds them to
        the blueprint.
      </p>
      <label className="block" htmlFor="lab-paste">
        Lab results
      </label>
      <textarea
        id="lab-paste"
        className="w-full rounded border p-1 font-mono text-xs"
        rows={4}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="my-1 flex gap-2">
        <button className="btn" disabled={!text.trim()} onClick={add}>
          Add results
        </button>
        {rows.length > 0 && (
          <button className="btn" onClick={clear}>
            Remove all
          </button>
        )}
      </div>
      {note && <p role="status">{note}</p>}
      {error && (
        <p role="alert" className="text-red-700">
          {error}
        </p>
      )}
      {rows.length > 0 ? (
        <table className="mt-2 w-full text-left text-xs">
          <thead>
            <tr>
              <th>Recorded (UTC)</th>
              <th>Version</th>
              <th>Check</th>
              <th>Target</th>
              <th>Result</th>
              <th>Measured</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td>{r.at}</td>
                <td>{r.version}</td>
                <td>{r.drill}</td>
                <td>{r.target}</td>
                <td className={r.result === "PASSED" ? "text-green-700" : "text-red-700"}>
                  {r.result}
                </td>
                <td>{r.measured}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="mt-2 text-slate-500">No lab results yet.</p>
      )}
    </section>
  );
}
