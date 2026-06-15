"use client";

import { useState, useRef, useCallback } from "react";
import type { Lead, SSEEvent } from "@/lib/api";

// ── Node state type ────────────────────────────────────────────────────
type NodeState = "idle" | "active" | "done";

interface PipelineState {
  researcher: NodeState;
  scorer:     NodeState;
  outreach:   NodeState;
  engagement: NodeState;
}

const NODES = [
  { key: "researcher", label: "Researcher",  icon: "🔍", desc: "Finding leads" },
  { key: "scorer",     label: "Scorer",       icon: "🎯", desc: "ICP scoring" },
  { key: "outreach",   label: "Outreach",     icon: "✉️",  desc: "Writing copy" },
  { key: "engagement", label: "Engagement",   icon: "📊", desc: "Monitoring" },
] as const;

// ── Default ICP for demo ───────────────────────────────────────────────
const DEFAULT_ICP = {
  industry:         "SaaS",
  job_titles:       ["CTO", "VP Engineering", "Head of Engineering"],
  company_size_min: 50,
  company_size_max: 500,
  geography:        "US",
  keywords:         ["cloud", "scale", "platform"],
};

// ── Main component ─────────────────────────────────────────────────────
export default function DemoPage() {
  const [pipeline, setPipeline] = useState<PipelineState>({
    researcher: "idle", scorer: "idle", outreach: "idle", engagement: "idle",
  });
  const [logs,      setLogs]      = useState<string[]>([]);
  const [leads,     setLeads]     = useState<Lead[]>([]);
  const [dmCount,   setDmCount]   = useState(0);
  const [running,   setRunning]   = useState(false);
  const [done,      setDone]      = useState(false);
  const [llmBadge,  setLlmBadge]  = useState<string | null>(null);
  const [industry,  setIndustry]  = useState(DEFAULT_ICP.industry);
  const [titles,    setTitles]    = useState(DEFAULT_ICP.job_titles.join(", "));
  const eventSourceRef = useRef<EventSource | null>(null);
  const logsEndRef     = useRef<HTMLDivElement>(null);

  const addLog = useCallback((msg: string) => {
    setLogs((prev) => [...prev, msg]);
    setTimeout(() => logsEndRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
  }, []);

  const activateNode = useCallback((node: keyof PipelineState) => {
    setPipeline((prev) => ({ ...prev, [node]: "active" }));
  }, []);

  const completeNode = useCallback((node: keyof PipelineState) => {
    setPipeline((prev) => ({ ...prev, [node]: "done" }));
  }, []);

  const reset = () => {
    eventSourceRef.current?.close();
    setPipeline({ researcher: "idle", scorer: "idle", outreach: "idle", engagement: "idle" });
    setLogs([]);
    setLeads([]);
    setDmCount(0);
    setRunning(false);
    setDone(false);
    setLlmBadge(null);
  };

  const runDemo = async () => {
    reset();
    setRunning(true);

    const icp = {
      industry,
      job_titles:       titles.split(",").map((t) => t.trim()).filter(Boolean),
      company_size_min: DEFAULT_ICP.company_size_min,
      company_size_max: DEFAULT_ICP.company_size_max,
    };

    // 1. POST /leads/run — trigger the pipeline
    let runId: string;
    try {
      const resp = await fetch("/api/leads/run", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify(icp),
      });
      const data = await resp.json();
      runId = data.run_id;
      addLog(`[System] Run started — ID: ${runId.slice(0, 8)}...`);
    } catch (e) {
      addLog(`[Error] Could not connect to API: ${e}`);
      setRunning(false);
      return;
    }

    // 2. Check LLM backend
    try {
      const h = await fetch("/api/health");
      const hd = await h.json();
      setLlmBadge(`${hd.llm_backend} · ${hd.model ?? "dev"}`);
    } catch {}

    // 3. Subscribe to SSE stream
    const es = new EventSource(`/api/stream/${runId}`);
    eventSourceRef.current = es;

    es.onmessage = (event) => {
      try {
        const evt: SSEEvent = JSON.parse(event.data);

        if (evt.type === "node_start") {
          const node = evt.node as keyof PipelineState;
          if (node in pipeline) activateNode(node);
          addLog(`[${evt.node}] Starting...`);
        }

        if (evt.type === "node_complete") {
          const node = evt.node as keyof PipelineState;
          if (node in pipeline) completeNode(node);
          addLog(`[${evt.node}] ✓ Complete`);
        }

        if (evt.type === "lead_found" && evt.lead) {
          setLeads((prev) => [...prev, evt.lead!]);
          addLog(`[Researcher] Found: ${evt.lead.first_name} ${evt.lead.last_name} @ ${evt.lead.company}`);
        }

        if (evt.message) addLog(evt.message);

        if (evt.type === "dm_queued") {
          setDmCount((c) => c + 1);
        }

        if (evt.type === "run_complete") {
          setDone(true);
          setRunning(false);
          addLog("[System] ✅ Pipeline complete!");
          es.close();
        }
      } catch {}
    };

    es.onerror = () => {
      if (!done) {
        addLog("[System] Stream ended.");
        setRunning(false);
        setDone(true);
      }
      es.close();
    };
  };

  return (
    <div className="min-h-screen bg-gray-950 text-white p-6">
      {/* Header */}
      <div className="max-w-6xl mx-auto">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-2xl font-bold">⚡ Live Pipeline Demo</h1>
            <p className="text-gray-400 text-sm mt-0.5">Watch the 4-node agent pipeline execute in real time</p>
          </div>
          <div className="flex items-center gap-3">
            {llmBadge && (
              <span className="text-xs bg-blue-900 border border-blue-700 text-blue-300 px-3 py-1 rounded-full">
                LLM: {llmBadge}
              </span>
            )}
            {running && (
              <span className="flex items-center gap-1.5 text-xs text-green-400">
                <span className="w-1.5 h-1.5 bg-green-400 rounded-full animate-pulse" />
                Running
              </span>
            )}
          </div>
        </div>

        {/* ICP form */}
        <div className="bg-gray-900 border border-gray-800 rounded-2xl p-5 mb-6">
          <h2 className="text-sm font-semibold text-gray-300 mb-3">Ideal Customer Profile (ICP)</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs text-gray-500 mb-1">Industry</label>
              <input
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-600 focus:outline-none focus:border-blue-500"
                value={industry}
                onChange={(e) => setIndustry(e.target.value)}
                disabled={running}
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">Job Titles (comma-separated)</label>
              <input
                className="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-600 focus:outline-none focus:border-blue-500"
                value={titles}
                onChange={(e) => setTitles(e.target.value)}
                disabled={running}
              />
            </div>
          </div>
          <div className="mt-4 flex gap-3">
            <button
              onClick={runDemo}
              disabled={running}
              className="bg-blue-600 hover:bg-blue-500 disabled:opacity-50 disabled:cursor-not-allowed px-5 py-2.5 rounded-xl font-semibold text-sm transition-colors"
            >
              {running ? "Running…" : "▶ Run Pipeline"}
            </button>
            <button
              onClick={reset}
              className="border border-gray-700 hover:border-gray-600 px-5 py-2.5 rounded-xl text-sm text-gray-400 hover:text-white transition-colors"
            >
              Reset
            </button>
          </div>
        </div>

        {/* Pipeline visualizer */}
        <div className="bg-gray-900 border border-gray-800 rounded-2xl p-6 mb-6">
          <h2 className="text-sm font-semibold text-gray-300 mb-5">Agent Pipeline</h2>
          <div className="flex items-center justify-center gap-2 flex-wrap">
            {NODES.map((node, i) => {
              const state = pipeline[node.key];
              return (
                <div key={node.key} className="flex items-center gap-2">
                  <div className={`pipeline-node ${state}`}>
                    <span className="text-2xl">{node.icon}</span>
                    <span className={`text-xs font-semibold mt-1 ${
                      state === "active" ? "text-blue-700"
                      : state === "done"  ? "text-green-700"
                      : "text-gray-500"
                    }`}>
                      {state === "active" ? "⟳ " : state === "done" ? "✓ " : ""}{node.label}
                    </span>
                    <span className="text-[10px] text-gray-400">{node.desc}</span>
                  </div>
                  {i < NODES.length - 1 && (
                    <div className={`w-8 h-0.5 ${
                      pipeline[NODES[i+1].key] !== "idle" ? "bg-blue-500" : "bg-gray-700"
                    } transition-colors duration-500`} />
                  )}
                </div>
              );
            })}
          </div>

          {/* Stats row */}
          <div className="grid grid-cols-3 gap-4 mt-6">
            <div className="bg-gray-800 rounded-xl p-4 text-center">
              <div className="text-2xl font-bold text-blue-400">{leads.length}</div>
              <div className="text-xs text-gray-500 mt-0.5">Leads Found</div>
            </div>
            <div className="bg-gray-800 rounded-xl p-4 text-center">
              <div className="text-2xl font-bold text-green-400">
                {leads.filter((l) => l.score && l.score >= 60).length}
              </div>
              <div className="text-xs text-gray-500 mt-0.5">Above ICP Threshold</div>
            </div>
            <div className="bg-gray-800 rounded-xl p-4 text-center">
              <div className="text-2xl font-bold text-yellow-400">{dmCount}</div>
              <div className="text-xs text-gray-500 mt-0.5">DMs Queued</div>
            </div>
          </div>
        </div>

        {/* Log + Lead cards */}
        <div className="grid md:grid-cols-2 gap-6">
          {/* Agent log */}
          <div className="bg-gray-900 border border-gray-800 rounded-2xl p-5">
            <h2 className="text-sm font-semibold text-gray-300 mb-3">Agent Log</h2>
            <div className="h-72 overflow-y-auto font-mono text-xs text-gray-400 space-y-1 bg-gray-950 rounded-xl p-3">
              {logs.length === 0 && (
                <p className="text-gray-600 italic">Run the pipeline to see agent logs…</p>
              )}
              {logs.map((log, i) => (
                <div key={i} className={`${
                  log.includes("[Error]")    ? "text-red-400"
                  : log.includes("✓")        ? "text-green-400"
                  : log.includes("[System]") ? "text-blue-400"
                  : "text-gray-400"
                }`}>
                  {log}
                </div>
              ))}
              <div ref={logsEndRef} />
            </div>
          </div>

          {/* Lead cards */}
          <div className="bg-gray-900 border border-gray-800 rounded-2xl p-5">
            <h2 className="text-sm font-semibold text-gray-300 mb-3">
              Leads Discovered
              {leads.length > 0 && (
                <span className="ml-2 bg-blue-600 text-white text-xs px-2 py-0.5 rounded-full">
                  {leads.length}
                </span>
              )}
            </h2>
            <div className="h-72 overflow-y-auto space-y-2">
              {leads.length === 0 && (
                <p className="text-gray-600 text-sm italic p-3">Leads will appear here as the Researcher finds them…</p>
              )}
              {leads.map((lead) => (
                <div
                  key={lead.id}
                  className="bg-gray-800 rounded-xl p-3 flex items-center justify-between animate-slide-up"
                >
                  <div>
                    <div className="font-medium text-sm text-white">
                      {lead.first_name} {lead.last_name}
                    </div>
                    <div className="text-xs text-gray-400">
                      {lead.job_title} @ {lead.company}
                    </div>
                  </div>
                  {lead.score !== undefined && (
                    <div className={`text-sm font-bold px-2.5 py-1 rounded-lg ${
                      lead.score >= 80 ? "bg-green-900/60 text-green-400"
                      : lead.score >= 60 ? "bg-blue-900/60 text-blue-400"
                      : "bg-gray-700 text-gray-400"
                    }`}>
                      {lead.score}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Done banner */}
        {done && (
          <div className="mt-6 bg-green-900/30 border border-green-700 rounded-2xl p-5 text-center animate-fade-in">
            <div className="text-2xl mb-2">✅</div>
            <div className="font-semibold text-green-300">Pipeline Complete!</div>
            <p className="text-green-400/70 text-sm mt-1">
              {leads.length} leads found · {leads.filter(l => l.score && l.score >= 60).length} above threshold ·{" "}
              {dmCount} DMs queued for review
            </p>
            <div className="flex justify-center gap-3 mt-4">
              <a href="/queue" className="bg-blue-600 hover:bg-blue-500 px-4 py-2 rounded-lg text-sm font-medium transition-colors">
                Review DM Queue →
              </a>
              <button onClick={reset} className="border border-gray-600 px-4 py-2 rounded-lg text-sm text-gray-400 hover:text-white transition-colors">
                Run Again
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
