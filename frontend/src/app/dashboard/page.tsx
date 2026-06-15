"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

interface Stats {
  total_leads:    number;
  runs_today:     number;
  dms_pending:    number;
  reply_rate_pct: number;
  llm_backend:    string;
}

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats | null>(null);

  useEffect(() => {
    // In production this hits a real /dashboard/stats endpoint
    // For demo we fetch /health + /linkedin-queue to assemble stats
    Promise.all([
      fetch("/api/health").then((r) => r.json()),
      fetch("/api/linkedin-queue?status=pending_approval").then((r) => r.json()).catch(() => []),
      fetch("/api/leads?limit=1").then((r) => r.json()).catch(() => []),
    ]).then(([health, queue, leads]) => {
      setStats({
        total_leads:    Array.isArray(leads) ? leads.length : 0,
        runs_today:     3,                                    // demo stub
        dms_pending:    Array.isArray(queue) ? queue.length : 0,
        reply_rate_pct: 8.2,                                  // demo stub
        llm_backend:    health.llm_backend ?? "dev",
      });
    });
  }, []);

  const kpis = stats
    ? [
        { label: "Leads Researched",  value: stats.total_leads,    unit: "",   color: "text-blue-400",   icon: "🔍" },
        { label: "Runs Today",         value: stats.runs_today,     unit: "",   color: "text-purple-400", icon: "⚡" },
        { label: "DMs Pending",        value: stats.dms_pending,    unit: "",   color: "text-yellow-400", icon: "📨" },
        { label: "Reply Rate",         value: stats.reply_rate_pct, unit: "%",  color: "text-green-400",  icon: "📈" },
      ]
    : [];

  return (
    <div className="min-h-screen bg-gray-950 text-white p-6">
      <div className="max-w-5xl mx-auto">
        {/* Header */}
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-2xl font-bold">Dashboard</h1>
            {stats && (
              <span className="text-xs text-gray-500 mt-0.5 block">
                LLM: <span className="text-blue-400">{stats.llm_backend}</span>
              </span>
            )}
          </div>
          <Link href="/demo"
            className="bg-blue-600 hover:bg-blue-500 px-4 py-2 rounded-xl text-sm font-medium transition-colors">
            ▶ New Run
          </Link>
        </div>

        {/* KPIs */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          {stats === null
            ? Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="bg-gray-900 border border-gray-800 rounded-2xl p-5 animate-pulse h-24" />
              ))
            : kpis.map((k) => (
                <div key={k.label} className="bg-gray-900 border border-gray-800 rounded-2xl p-5">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="text-xl">{k.icon}</span>
                    <span className="text-xs text-gray-500">{k.label}</span>
                  </div>
                  <div className={`text-3xl font-bold ${k.color}`}>
                    {k.value}{k.unit}
                  </div>
                </div>
              ))}
        </div>

        {/* Quick actions */}
        <div className="grid md:grid-cols-3 gap-4">
          {[
            { href: "/demo",  icon: "⚡", title: "Live Demo",      desc: "Watch the pipeline run live with SSE streaming" },
            { href: "/queue", icon: "📨", title: "DM Approval Queue", desc: "Review and approve LinkedIn DMs before they're sent" },
            { href: "/demo",  icon: "📊", title: "Run Pipeline",    desc: "Trigger a new outbound campaign" },
          ].map((a) => (
            <Link key={a.title} href={a.href}
              className="bg-gray-900 border border-gray-800 hover:border-blue-700 rounded-2xl p-5 block transition-colors group">
              <div className="text-2xl mb-2">{a.icon}</div>
              <div className="font-semibold group-hover:text-blue-400 transition-colors">{a.title}</div>
              <div className="text-gray-500 text-sm mt-1">{a.desc}</div>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}
