/**
 * Image Guard Extension — client-side enforcement of the homelab
 * <=5-images-per-completion rule (twin of litellm/homelab_guardrails.py
 * and skills/runner/image_guard.py).
 *
 * WHY: llm.choukalos.com sits behind Cloudflare's 120 s origin read
 * timeout (not configurable). A >5-image turn 524s, and the images stay
 * in the conversation context so EVERY later turn of the session 524s
 * too — and an agent that retries the rejected request unchanged can
 * never succeed. This extension enforces the cap BEFORE the request
 * leaves the client: image parts beyond the newest 5 are replaced on the
 * wire with a text annotation pointing at the mcp_vision tools
 * (vision_analyze_image / vision_analyze_video — they batch at <=5 per
 * model call and bypass Cloudflare). The turn still completes; the model
 * gets an actionable correction instead of a 400/524.
 *
 * Enforcement point: `before_provider_request` — the last stop before
 * the payload hits the gateway, so it covers images from every source
 * (read-tool attachments, user prompts, tool results).
 *
 * Wire formats handled: image_url (OpenAI chat), input_image (OpenAI
 * Responses API), image (Anthropic-style, incl. nested inside
 * tool_result blocks).
 *
 * Privacy: counts only in the metrics line — never image data, prompt
 * text, or paths.
 *
 * Installation: copy to ~/.pi/agent/extensions/ (global) or
 * .pi/extensions/ (project-local), then /reload.
 */

import { type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { appendFileSync, existsSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import { homedir } from "node:os";

const MAX_IMAGES = 5; // keep in sync with litellm/homelab_guardrails.py
const IMAGE_PART_TYPES = new Set(["image_url", "input_image", "image"]);

const METRICS_DIR = join(homedir(), ".pi");
const METRICS_FILE = join(METRICS_DIR, "metrics.jsonl");

const ANNOTATION =
  "[image-guard: this image was omitted from the request — the " +
  `conversation carried more than ${MAX_IMAGES} images, which the ` +
  "homelab guardrail rejects and Cloudflare's 120s origin timeout " +
  "cannot serve. To analyze it, use the mcp_vision tools " +
  "(vision_analyze_image / vision_analyze_video) — they batch at " +
  `<= ${MAX_IMAGES} images per model call — or re-attach at most ` +
  `${MAX_IMAGES} images per turn.]`;

interface ImageLocation {
  msgIndex: number;
  /** Index of the tool_result BLOCK in the message content, for nested
   *  images; undefined when the image part sits directly in content. */
  blockIndex?: number;
  partIndex: number;
  partType: string;
}

function isImagePart(part: unknown): part is { type: string } {
  return (
    typeof part === "object" &&
    part !== null &&
    IMAGE_PART_TYPES.has((part as { type?: string }).type ?? "")
  );
}

function textReplacement(partType: string): Record<string, unknown> {
  // Responses API input items use input_text; chat + Anthropic use text.
  if (partType === "input_image") {
    return { type: "input_text", text: ANNOTATION };
  }
  return { type: "text", text: ANNOTATION };
}

/** Collect image-part locations in a message's content (incl. nested
 *  tool_result blocks, Anthropic-style). */
function collectLocations(
  message: Record<string, unknown>,
  msgIndex: number,
  out: ImageLocation[],
): void {
  const content = message.content;
  if (!Array.isArray(content)) return;
  for (let i = 0; i < content.length; i++) {
    const part = content[i];
    if (!part || typeof part !== "object") continue;
    const p = part as Record<string, unknown>;
    if (isImagePart(p)) {
      out.push({ msgIndex, partIndex: i, partType: p.type as string });
    } else if (p.type === "tool_result" && Array.isArray(p.content)) {
      // Anthropic tool_result blocks can carry images.
      const nested = p.content as Array<Record<string, unknown>>;
      for (let j = 0; j < nested.length; j++) {
        if (isImagePart(nested[j])) {
          out.push({
            msgIndex,
            blockIndex: i,
            partIndex: j,
            partType: (nested[j] as { type: string }).type,
          });
        }
      }
    }
  }
}

function logMetric(fields: Record<string, unknown>): void {
  try {
    if (!existsSync(METRICS_DIR)) mkdirSync(METRICS_DIR, { recursive: true });
    appendFileSync(
      METRICS_FILE,
      JSON.stringify({ timestamp: new Date().toISOString(), event_type: "image_guard", ...fields }) + "\n",
    );
  } catch {
    // metrics are best-effort; never break the session over them
  }
}

export default function (pi: ExtensionAPI) {
  let lastNotifyMs = 0;

  pi.on("before_provider_request", (event, ctx) => {
    try {
      const payload = event.payload as Record<string, unknown>;
      // OpenAI/Anthropic use `messages`; the Responses API uses `input`.
      const key = Array.isArray(payload.messages)
        ? "messages"
        : Array.isArray(payload.input)
          ? "input"
          : null;
      if (!key) return;
      const items = payload[key] as Array<Record<string, unknown>>;

      const locations: ImageLocation[] = [];
      items.forEach((item, i) => {
        if (item && typeof item === "object") collectLocations(item, i, locations);
      });

      if (locations.length <= MAX_IMAGES) return; // compliant — untouched

      const nAnnotate = locations.length - MAX_IMAGES;
      // Annotate the OLDEST images; keep the newest MAX_IMAGES.
      const oldest = locations.slice(0, nAnnotate);

      // Copy-on-write: only touched messages are shallow-copied.
      const out = items.slice();
      const copied = new Map<number, Array<Record<string, unknown>>>();
      const contentOf = (msgIndex: number): Array<Record<string, unknown>> => {
        let content = copied.get(msgIndex);
        if (!content) {
          const src = out[msgIndex];
          content = Array.isArray(src.content)
            ? (src.content as Array<Record<string, unknown>>).slice()
            : [];
          copied.set(msgIndex, content);
          out[msgIndex] = { ...src, content };
        }
        return content;
      };
      for (const loc of oldest) {
        const content = contentOf(loc.msgIndex);
        if (loc.blockIndex === undefined) {
          content[loc.partIndex] = textReplacement(loc.partType);
        } else {
          // Nested inside a tool_result block: copy the block too so the
          // original payload object is never mutated.
          const block = content[loc.blockIndex] as {
            content: Array<Record<string, unknown>>;
          };
          const nestedContent = (block.content ?? []).slice();
          nestedContent[loc.partIndex] = textReplacement(loc.partType);
          content[loc.blockIndex] = { ...block, content: nestedContent };
        }
      }

      logMetric({
        model: (payload.model as string) ?? ctx.model?.id,
        n_images: locations.length,
        n_annotated: nAnnotate,
        kept: MAX_IMAGES,
      });

      // Throttled user notice (rewrites can fire every turn of a
      // poisoned session; one notice per 30 s is enough signal).
      const now = Date.now();
      if (now - lastNotifyMs > 30_000) {
        lastNotifyMs = now;
        ctx.ui.notify(
          `image-guard: ${locations.length} images in context exceeded the ${MAX_IMAGES}-image cap; ` +
            `the ${nAnnotate} oldest were replaced with an mcp_vision pointer for this request. ` +
            `Use mcp_vision (vision_analyze_image / vision_analyze_video) or batches of <=${MAX_IMAGES}.`,
          "warning",
        );
      }

      return { ...payload, [key]: out };
    } catch (err) {
      // Fail open: the gateway guardrail (homelab_guardrails.py) is the
      // server-side backstop; never kill a turn over a guard bug.
      console.error("[image-guard] rewrite failed, failing open:", err);
      return;
    }
  });
}
