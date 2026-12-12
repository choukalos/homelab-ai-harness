/**
 * Execution Tracer Extension (P2-1) — client-side instrumentation for pi sessions.
 *
 * Tracks session lifecycle, model usage, tool calls/errors, and skill activations.
 * Writes events to metrics.jsonl for aggregation into the harness KPI system.
 *
 * Events tracked:
 * - session_start / session_shutdown (duration, model, cwd)
 * - model_select (model changes)
 * - tool_execution_start / tool_execution_end (tool calls, errors, duration)
 * - agent_start / agent_end (run boundaries)
 *
 * Exclusion: Sessions with "eval" or "benchmark" in the cwd or session name
 * are excluded from production metrics (flow-next lesson from harness_todo P2-1).
 *
 * Output: ~/.pi/metrics.jsonl (one JSON object per line, append-only)
 */

import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { appendFileSync, existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { homedir } from "node:os";

interface MetricsEvent {
  timestamp: string;
  event_type: string;
  session_id?: string;
  session_name?: string;
  model?: string;
  tool_name?: string;
  tool_call_id?: string;
  duration_ms?: number;
  is_error?: boolean;
  error_message?: string;
  cwd?: string;
  [key: string]: unknown;
}

const METRICS_DIR = join(homedir(), ".pi");
const METRICS_FILE = join(METRICS_DIR, "metrics.jsonl");

// Ensure metrics directory exists
if (!existsSync(METRICS_DIR)) {
  mkdirSync(METRICS_DIR, { recursive: true });
}

function isExcludedSession(cwd?: string, sessionName?: string): boolean {
  const lowerCwd = (cwd || "").toLowerCase();
  const lowerName = (sessionName || "").toLowerCase();
  return lowerCwd.includes("eval") || lowerCwd.includes("benchmark") ||
         lowerName.includes("eval") || lowerName.includes("benchmark");
}

function writeEvent(event: MetricsEvent): void {
  try {
    const line = JSON.stringify(event) + "\n";
    appendFileSync(METRICS_FILE, line, "utf-8");
  } catch (error) {
    // Best-effort: metrics should never crash the session
    console.error("Failed to write metrics event:", error);
  }
}

export default function (pi: ExtensionAPI) {
  let sessionStartTime: number | null = null;
  let currentSessionId: string | null = null;
  let currentSessionName: string | null = null;
  let currentModel: string | null = null;
  let excluded = false;

  // Track session lifecycle
  pi.on("session_start", async (event, ctx) => {
    sessionStartTime = Date.now();
    currentSessionId = ctx.sessionManager.getSessionId();
    currentSessionName = ctx.sessionManager.getSessionName();
    currentModel = `${ctx.model.provider}/${ctx.model.id}`;

    const cwd = process.cwd();
    excluded = isExcludedSession(cwd, currentSessionName);

    if (!excluded) {
      writeEvent({
        timestamp: new Date().toISOString(),
        event_type: "session_start",
        session_id: currentSessionId,
        session_name: currentSessionName,
        model: currentModel,
        cwd,
      });
    }
  });

  pi.on("session_shutdown", async (event, ctx) => {
    if (excluded || !sessionStartTime) return;

    const duration = Date.now() - sessionStartTime;
    writeEvent({
      timestamp: new Date().toISOString(),
      event_type: "session_shutdown",
      session_id: currentSessionId,
      session_name: currentSessionName,
      duration_ms: duration,
      reason: event.reason,
    });

    // Reset state
    sessionStartTime = null;
    currentSessionId = null;
    currentSessionName = null;
    currentModel = null;
    excluded = false;
  });

  // Track model changes
  pi.on("model_select", async (event, ctx) => {
    if (excluded) return;

    currentModel = `${event.model.provider}/${event.model.id}`;
    writeEvent({
      timestamp: new Date().toISOString(),
      event_type: "model_select",
      session_id: currentSessionId,
      model: currentModel,
      source: event.source,
    });
  });

  // Track tool execution
  pi.on("tool_execution_start", async (event, ctx) => {
    if (excluded) return;

    writeEvent({
      timestamp: new Date().toISOString(),
      event_type: "tool_execution_start",
      session_id: currentSessionId,
      tool_name: event.toolName,
      tool_call_id: event.toolCallId,
    });
  });

  pi.on("tool_execution_end", async (event, ctx) => {
    if (excluded) return;

    const isError = event.result?.isError || false;
    const errorMessage = isError && event.result?.content
      ? (typeof event.result.content === "string"
          ? event.result.content
          : JSON.stringify(event.result.content))
      : undefined;

    writeEvent({
      timestamp: new Date().toISOString(),
      event_type: "tool_execution_end",
      session_id: currentSessionId,
      tool_name: event.toolName,
      tool_call_id: event.toolCallId,
      duration_ms: event.durationMs,
      is_error: isError,
      error_message: errorMessage,
    });
  });

  // Track agent runs (for session duration accuracy)
  pi.on("agent_start", async (event, ctx) => {
    if (excluded) return;

    writeEvent({
      timestamp: new Date().toISOString(),
      event_type: "agent_start",
      session_id: currentSessionId,
      model: currentModel,
    });
  });

  pi.on("agent_end", async (event, ctx) => {
    if (excluded) return;

    writeEvent({
      timestamp: new Date().toISOString(),
      event_type: "agent_end",
      session_id: currentSessionId,
      message_count: event.messages?.length || 0,
    });
  });

  // Track skill activations (skills are loaded as tools in pi)
  pi.on("tool_call", async (event, ctx) => {
    if (excluded) return;

    // Detect skill tool calls (skills are exposed as tools with skill: prefix or similar)
    // This is a heuristic — adjust based on how skills are actually named in your setup
    const isSkillCall = event.toolName.startsWith("skill:") ||
                        event.toolName.includes("skill_") ||
                        event.toolName === "read_skill";

    if (isSkillCall) {
      writeEvent({
        timestamp: new Date().toISOString(),
        event_type: "skill_activation",
        session_id: currentSessionId,
        tool_name: event.toolName,
        tool_call_id: event.toolCallId,
      });
    }
  });
}