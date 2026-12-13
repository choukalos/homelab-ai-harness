/**
 * Context Budget Extension (P1-3a C1) — pi client-side first-turn
 * composition measurement.
 *
 * Logs ONE line per session at the first agent run to ~/.pi/metrics.jsonl
 * (rides the P2-1 metrics sink): the token weight of everything the
 * session carries BEFORE the first user message —
 *
 *   - system prompt (chars → est. tokens)
 *   - tool definitions (active tool count + one-line snippet tokens)
 *   - skill catalog (loaded skills: name + description tokens)
 *   - context files (AGENTS.md & friends: content tokens, per file)
 *
 * Token figures are ESTIMATES: ceil(chars / 4) — a labelled heuristic.
 * Exact tokenizer numbers come from the provider side; this extension
 * exists to make first-turn composition MEASURABLE per client so the
 * P1-3a C1 gate ("numbers exist before any C2 scoping cut is proposed")
 * can be honoured — measure → scope, never guess.
 *
 * Privacy: counts and token estimates ONLY — never prompt text, tool
 * bodies, skill bodies, context-file contents, or secrets.
 *
 * Exclusion: sessions with "eval" or "benchmark" in the cwd or session
 * name are excluded (flow-next lesson from harness_todo P2-1).
 *
 * Installation: copy to ~/.pi/agent/extensions/ (global) or
 * .pi/extensions/ (project-local), then /reload.
 */

import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { appendFileSync, existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { homedir } from "node:os";

interface ContextBudgetEvent {
  timestamp: string;
  event_type: "context_budget";
  session_id?: string;
  session_name?: string;
  model?: string;
  cwd?: string;
  system_prompt_chars: number;
  system_prompt_tokens: number;
  tool_count: number;
  tool_snippet_tokens: number;
  skill_count: number;
  skill_catalog_tokens: number;
  context_file_count: number;
  context_file_tokens: number;
  context_files: Array<{ path: string; chars: number; tokens: number }>;
  est_method: "ceil(chars/4)";
  [key: string]: unknown;
}

const METRICS_DIR = join(homedir(), ".pi");
const METRICS_FILE = join(METRICS_DIR, "metrics.jsonl");

if (!existsSync(METRICS_DIR)) {
  mkdirSync(METRICS_DIR, { recursive: true });
}

function estTokens(text: string | undefined | null): number {
  if (!text) return 0;
  return Math.ceil(text.length / 4);
}

function isExcludedSession(cwd?: string, sessionName?: string): boolean {
  const lowerCwd = (cwd || "").toLowerCase();
  const lowerName = (sessionName || "").toLowerCase();
  return (
    lowerCwd.includes("eval") ||
    lowerCwd.includes("benchmark") ||
    lowerName.includes("eval") ||
    lowerName.includes("benchmark")
  );
}

function writeEvent(event: ContextBudgetEvent): void {
  try {
    appendFileSync(METRICS_FILE, JSON.stringify(event) + "\n", "utf-8");
  } catch (error) {
    // Best-effort: measurement must never take a session down.
    console.error("Failed to write context budget event:", error);
  }
}

export default function (pi: ExtensionAPI) {
  let logged = false; // one line per session, at the first run

  pi.on("before_agent_start", async (event, ctx) => {
    if (logged) return; // first turn only
    try {
      const cwd = process.cwd();
      let sessionName: string | undefined;
      try {
        sessionName = ctx.sessionManager.getSessionName();
      } catch {
        /* name is optional */
      }
      if (isExcludedSession(cwd, sessionName)) return;

      const systemPrompt = event.systemPrompt || "";
      const opts = (event as { systemPromptOptions?: any }).systemPromptOptions;

      // Tool definitions: active tool names + the one-line snippets the
      // prompt carries for them (the declarations' weight in-context).
      const selectedTools: string[] = opts?.selectedTools ?? [];
      const toolSnippets: Record<string, string> = opts?.toolSnippets ?? {};
      let toolSnippetChars = 0;
      for (const name of selectedTools) {
        toolSnippetChars += name.length + (toolSnippets[name] || "").length;
      }

      // Skill catalog: name + description of every loaded skill (the
      // always-visible part; bodies load on demand — progressive
      // disclosure, unchanged).
      const skills: Array<{ name?: string; description?: string }> =
        opts?.skills ?? [];
      let skillChars = 0;
      for (const skill of skills) {
        skillChars += (skill.name || "").length + (skill.description || "").length;
      }

      // Context files: AGENTS.md & friends — path + size only, never
      // content (privacy).
      const contextFiles: Array<{ path: string; content: string }> =
        opts?.contextFiles ?? [];
      const fileRows = contextFiles.map((f) => ({
        path: String(f.path || ""),
        chars: (f.content || "").length,
        tokens: estTokens(f.content),
      }));
      const contextFileTokens = fileRows.reduce((sum, f) => sum + f.tokens, 0);

      let sessionId: string | undefined;
      try {
        sessionId = ctx.sessionManager.getSessionId();
      } catch {
        /* optional */
      }

      writeEvent({
        timestamp: new Date().toISOString(),
        event_type: "context_budget",
        session_id: sessionId,
        session_name: sessionName,
        model: `${ctx.model?.provider ?? "?"}/${ctx.model?.id ?? "?"}`,
        cwd,
        system_prompt_chars: systemPrompt.length,
        system_prompt_tokens: estTokens(systemPrompt),
        tool_count: selectedTools.length,
        tool_snippet_tokens: Math.ceil(toolSnippetChars / 4),
        skill_count: skills.length,
        skill_catalog_tokens: Math.ceil(skillChars / 4),
        context_file_count: fileRows.length,
        context_file_tokens: contextFileTokens,
        context_files: fileRows,
        est_method: "ceil(chars/4)",
      });
      logged = true;
    } catch (error) {
      // Measurement never breaks the run.
      console.error("Context budget extension error:", error);
    }
  });
}