"use client";
import Link from "next/link";

export default function LandingPage() {
  return (
    <main className="min-h-screen bg-gradient-to-br from-blue-950 via-blue-900 to-blue-800 text-white">
      {/* Nav */}
      <nav className="flex items-center justify-between px-8 py-5 max-w-6xl mx-auto">
        <span className="text-xl font-bold tracking-tight">⚡ Sales Automation Agents</span>
        <div className="flex gap-4">
          <Link href="/demo" className="text-blue-200 hover:text-white transition-colors text-sm">Live Demo</Link>
          <Link href="/login" className="bg-white text-blue-900 px-4 py-2 rounded-lg text-sm font-medium hover:bg-blue-50 transition-colors">Sign In</Link>
        </div>
      </nav>

      {/* Hero */}
      <section className="max-w-4xl mx-auto px-8 pt-20 pb-16 text-center">
        <div className="inline-flex items-center gap-2 bg-blue-800/60 border border-blue-600 rounded-full px-4 py-1.5 text-sm text-blue-200 mb-6">
          <span className="w-2 h-2 bg-green-400 rounded-full animate-pulse"></span>
          153 tests passing · Free with Ollama · Zero vendor lock-in
        </div>
        <h1 className="text-5xl font-bold tracking-tight mb-5 leading-tight">
          B2B Outbound Sales on<br />
          <span className="text-blue-300">Autopilot</span>
        </h1>
        <p className="text-blue-200 text-lg mb-8 max-w-2xl mx-auto">
          Multi-agent AI system: researches LinkedIn leads, scores them against your ICP,
          writes personalised emails and DMs — while you stay in control with a human approval queue.
        </p>
        <div className="flex items-center justify-center gap-4 flex-wrap">
          <Link href="/demo" className="bg-blue-500 hover:bg-blue-400 px-6 py-3 rounded-xl font-semibold transition-colors shadow-lg shadow-blue-900/40">
            Watch Live Demo →
          </Link>
          <a href="https://github.com/your-org/sales-automation-agents" target="_blank"
             className="border border-blue-600 hover:border-blue-400 px-6 py-3 rounded-xl font-medium transition-colors text-blue-200 hover:text-white">
            GitHub
          </a>
        </div>
      </section>

      {/* Stats */}
      <section className="max-w-4xl mx-auto px-8 pb-16">
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {[
            { label: "Leads researched / min", value: "30+" },
            { label: "Time saved / SDR / mo", value: "123 hrs" },
            { label: "Reply rate uplift", value: "5-6x" },
            { label: "LLM cost (Ollama)", value: "$0" },
          ].map((s) => (
            <div key={s.label} className="bg-blue-800/40 border border-blue-700 rounded-xl p-5 text-center">
              <div className="text-3xl font-bold text-white mb-1">{s.value}</div>
              <div className="text-blue-300 text-xs">{s.label}</div>
            </div>
          ))}
        </div>
      </section>

      {/* Features */}
      <section className="max-w-4xl mx-auto px-8 pb-24">
        <div className="grid md:grid-cols-3 gap-5">
          {[
            { icon: "🔍", title: "LinkedIn Research", desc: "Proxycurl API — ToS-safe profile data. No browser bots, no account ban risk." },
            { icon: "🎯", title: "ICP Scoring", desc: "Rule-based (free) or Ollama/GPT-4o-mini. Every lead scored 0-100 against your ICP." },
            { icon: "✉️", title: "Personalised Outreach", desc: "Cold email saved as Gmail draft. LinkedIn DM queued for human approval — never auto-sends." },
            { icon: "📡", title: "Live SSE Stream", desc: "Watch the 4-node agent pipeline execute in real time. See leads appear as they're found." },
            { icon: "🔒", title: "Multi-tenant SaaS", desc: "PostgreSQL Row-Level Security. Each tenant's data is isolated at the database level." },
            { icon: "☁️", title: "GCP Production", desc: "Cloud Run + Cloud SQL + Redis + Cloud Armor WAF. Auto-scales to zero." },
          ].map((f) => (
            <div key={f.title} className="bg-blue-800/30 border border-blue-700/50 rounded-xl p-5">
              <div className="text-2xl mb-2">{f.icon}</div>
              <div className="font-semibold mb-1.5">{f.title}</div>
              <div className="text-blue-300 text-sm leading-relaxed">{f.desc}</div>
            </div>
          ))}
        </div>
      </section>
    </main>
  );
}
