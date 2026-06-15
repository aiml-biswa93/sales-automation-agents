"use client";

import { useEffect, useState } from "react";
import type { DmQueueItem } from "@/lib/api";

export default function QueuePage() {
  const [items,    setItems]    = useState<DmQueueItem[]>([]);
  const [loading,  setLoading]  = useState(true);
  const [editing,  setEditing]  = useState<Record<string, string>>({});

  const load = async () => {
    setLoading(true);
    try {
      const r = await fetch("/api/linkedin-queue?status=pending_approval");
      const d = await r.json();
      setItems(Array.isArray(d) ? d : d.items ?? []);
    } catch {
      setItems([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const approve = async (item: DmQueueItem) => {
    await fetch(`/api/linkedin-queue/${item.id}/approve`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ edited_text: editing[item.id] ?? item.dm_text }),
    });
    setItems((prev) => prev.filter((i) => i.id !== item.id));
  };

  const reject = async (item: DmQueueItem) => {
    await fetch(`/api/linkedin-queue/${item.id}/reject`, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ reason: "Rejected via UI" }),
    });
    setItems((prev) => prev.filter((i) => i.id !== item.id));
  };

  return (
    <div className="min-h-screen bg-gray-950 text-white p-6">
      <div className="max-w-3xl mx-auto">
        <div className="mb-6">
          <h1 className="text-2xl font-bold">LinkedIn DM Approval Queue</h1>
          <p className="text-gray-400 text-sm mt-1">
            Review and edit each DM before approving. DMs are never sent automatically.
          </p>
        </div>

        {loading && (
          <div className="space-y-4">
            {[1, 2, 3].map((i) => (
              <div key={i} className="bg-gray-900 border border-gray-800 rounded-2xl p-5 animate-pulse h-44" />
            ))}
          </div>
        )}

        {!loading && items.length === 0 && (
          <div className="text-center py-20 text-gray-600">
            <div className="text-4xl mb-3">📭</div>
            <div className="font-medium">Queue is empty</div>
            <p className="text-sm mt-1">Run the pipeline from the Demo page to generate DMs.</p>
          </div>
        )}

        <div className="space-y-4">
          {items.map((item) => (
            <div key={item.id} className="bg-gray-900 border border-gray-800 rounded-2xl p-5">
              {/* Lead info */}
              {item.lead && (
                <div className="flex items-center gap-3 mb-3 pb-3 border-b border-gray-800">
                  <div className="w-9 h-9 bg-blue-800 rounded-full flex items-center justify-center text-sm font-bold">
                    {item.lead.first_name?.[0]}{item.lead.last_name?.[0]}
                  </div>
                  <div>
                    <div className="font-medium text-sm">
                      {item.lead.first_name} {item.lead.last_name}
                    </div>
                    <div className="text-gray-500 text-xs">
                      {item.lead.job_title} @ {item.lead.company}
                      {item.lead.score !== undefined && (
                        <span className="ml-2 text-blue-400 font-medium">Score: {item.lead.score}</span>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* DM text (editable) */}
              <label className="block text-xs text-gray-500 mb-1.5">DM Message (editable before approving)</label>
              <textarea
                className="w-full bg-gray-800 border border-gray-700 rounded-xl px-3 py-2 text-sm text-white resize-none focus:outline-none focus:border-blue-500 leading-relaxed"
                rows={5}
                value={editing[item.id] ?? item.dm_text}
                onChange={(e) =>
                  setEditing((prev) => ({ ...prev, [item.id]: e.target.value }))
                }
              />

              {/* Actions */}
              <div className="flex gap-3 mt-3">
                <button
                  onClick={() => approve(item)}
                  className="bg-green-700 hover:bg-green-600 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
                >
                  ✓ Approve
                </button>
                <button
                  onClick={() => reject(item)}
                  className="bg-red-900/60 hover:bg-red-800 border border-red-800 px-4 py-2 rounded-lg text-sm font-medium transition-colors text-red-300"
                >
                  ✕ Reject
                </button>
                {item.lead?.linkedin_url && (
                  <a
                    href={item.lead.linkedin_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="ml-auto text-xs text-gray-500 hover:text-blue-400 transition-colors self-center"
                  >
                    View Profile →
                  </a>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
