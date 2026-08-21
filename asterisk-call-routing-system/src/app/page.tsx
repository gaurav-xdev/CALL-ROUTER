import { db } from "@/db";
import { sql } from "drizzle-orm";

export const dynamic = "force-dynamic";

const stack = [
  { name: "Asterisk + PJSIP", role: "Owns the real-time call, dialplan, RTP" },
  { name: "FastAPI routing service", role: "Deterministic routing decisions (Python 3.11)" },
  { name: "PostgreSQL", role: "Routing rules, call logs, circuit-breaker state" },
  { name: "n8n", role: "Admin automation & notifications — off the audio path" },
  { name: "Caddy", role: "TLS-terminated reverse proxy for the admin API" },
  { name: "UFW + Fail2ban", role: "VPS network hardening" },
];

export default async function HomePage() {
  await db.execute(sql`select 1`);

  return (
    <main className="min-h-screen px-6 py-16">
      <section className="mx-auto w-full max-w-3xl rounded-3xl bg-white p-10 shadow-[0_24px_60px_rgba(16,24,40,0.12)]">
        <p className="m-0 text-sm uppercase tracking-[0.08em] text-slate-600">
          Self-hosted telephony
        </p>
        <h1 className="mt-4 text-[clamp(2rem,5vw,3.25rem)] font-semibold leading-[1.05] text-slate-950">
          Voxy Call Router
        </h1>
        <p className="mt-4 text-base text-slate-700">
          A real, deployable inbound call-routing system for Asterisk. The complete,
          self-hosted repository — Docker Compose stack, PJSIP dialplan, FastAPI routing
          engine, n8n admin workflow, and VPS hardening scripts — lives in{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5 text-sm">
            voxy-call-router/
          </code>{" "}
          at the root of this repository.
        </p>

        <div className="mt-8 rounded-2xl border border-slate-200 bg-slate-50 p-5">
          <p className="text-sm font-semibold text-slate-800">Architecture</p>
          <pre className="mt-2 overflow-x-auto text-xs leading-relaxed text-slate-600">
{`Caller → SIP/PSTN Provider → Internet → VPS
  → Asterisk (PJSIP) → Call Routing Service (FastAPI) → PostgreSQL
  → Routing decision → Asterisk → Destination number / SIP endpoint`}
          </pre>
        </div>

        <ul className="mt-6 divide-y divide-slate-100">
          {stack.map((item) => (
            <li key={item.name} className="flex items-center justify-between py-3 text-sm">
              <span className="font-medium text-slate-900">{item.name}</span>
              <span className="text-slate-500">{item.role}</span>
            </li>
          ))}
        </ul>

        <div className="mt-8 rounded-2xl bg-slate-950 p-5 text-slate-100">
          <p className="text-sm font-semibold">Deploy on a real Ubuntu 24.04 VPS</p>
          <pre className="mt-2 overflow-x-auto text-xs leading-relaxed text-slate-300">
{`cd voxy-call-router
sudo bash scripts/install.sh
cp .env.example .env && nano .env
docker compose up -d --build
bash scripts/healthcheck.sh`}
          </pre>
        </div>

        <p className="mt-6 text-sm text-slate-600">
          This preview page is served by the platform&apos;s Next.js/PostgreSQL runtime and only
          confirms the database connection is alive (see{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5">/api/health</code>). The actual
          telephony stack (Asterisk, the routing API, n8n) is a separate, independently
          deployable system meant to run on your own VPS with a real SIP/PSTN provider — see{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5">voxy-call-router/README.md</code>.
        </p>
      </section>
    </main>
  );
}
