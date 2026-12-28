import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import {
  ConfigError,
  DEFAULTS,
  fetchModelCostRates,
  loadConfig,
  loadEnv,
  loadEnvFileVars,
  parseAgentSlugs,
  parseConfig,
  parseDotEnv,
  parseOwnerModels,
  parseUserKeys,
  validateModelAtBoot,
  validateOwnerModelsAtBoot,
  validateUserKeysAtBoot,
  type FetchLike,
  type KanbanConfig,
} from "./config.js";

const baseEnv = {
  LITELLM_BASE_URL: "https://llm.choukalos.com/v1",
  LITELLM_API_KEY: "sk-test",
  MODEL: "matrix-coder",
};

test("applies defaults for optional vars", () => {
  const cfg = parseConfig({ ...baseEnv });
  assert.equal(cfg.litellm.baseUrl, "https://llm.choukalos.com/v1");
  assert.equal(cfg.litellm.apiKey, "sk-test");
  assert.equal(cfg.model, "matrix-coder");
  assert.equal(cfg.githubToken, undefined);
  assert.equal(cfg.db.driver, "sqlite");
  assert.equal(cfg.db.sqlitePath, "/data/kanban.db");
  assert.equal(cfg.db.mysql, undefined);
  assert.equal(cfg.workspace.hostPath, DEFAULTS.HOST_WORKSPACE_PATH);
  assert.equal(cfg.harness.repoUrl, DEFAULTS.HARNESS_REPO_URL);
  assert.equal(cfg.harness.skillsPath, DEFAULTS.HARNESS_SKILLS_PATH);
  assert.deepEqual(cfg.thinking, {
    groom: "xhigh",
    task: "medium",
    qa: "xhigh",
    summary: "medium",
  });
  assert.equal(cfg.mediaConcurrentTasks, 1);
  assert.equal(cfg.nonMediaConcurrentTasks, 2);
  assert.equal(cfg.agentConcurrentTasks, 1);
  assert.deepEqual(cfg.agentSlugs, []);
  assert.equal(cfg.server.bindAddr, DEFAULTS.BIND_ADDR);
  assert.equal(cfg.server.port, 3000);
});

test("normalizes trailing slashes on LITELLM_BASE_URL", () => {
  const cfg = parseConfig({ ...baseEnv, LITELLM_BASE_URL: "https://llm.example.com/v1///" });
  assert.equal(cfg.litellm.baseUrl, "https://llm.example.com/v1");
});

test("missing required vars fail fast with a clear error", () => {
  const noModel = { ...baseEnv, MODEL: "" };
  assert.throws(() => parseConfig(noModel), /MODEL is required/);
  const noUrl = { ...baseEnv, LITELLM_BASE_URL: "" };
  assert.throws(() => parseConfig(noUrl), /LITELLM_BASE_URL/);
  const noKey = { ...baseEnv, LITELLM_API_KEY: "" };
  assert.throws(() => parseConfig(noKey), /LITELLM_API_KEY is required/);
});

test("invalid DB_DRIVER fails", () => {
  assert.throws(() => parseConfig({ ...baseEnv, DB_DRIVER: "postgres" }), /DB_DRIVER/);
});

test("SQLITE_PATH override", () => {
  const cfg = parseConfig({ ...baseEnv, SQLITE_PATH: "/tmp/local/kanban.db" });
  assert.equal(cfg.db.sqlitePath, "/tmp/local/kanban.db");
});

test("mysql driver requires all MYSQL_* vars", () => {
  assert.throws(
    () => parseConfig({ ...baseEnv, DB_DRIVER: "mysql" }),
    (err: unknown) =>
      err instanceof ConfigError &&
      /MYSQL_HOST is required/.test(err.message) &&
      /MYSQL_USER is required/.test(err.message) &&
      /MYSQL_PASSWORD is required/.test(err.message) &&
      /MYSQL_DATABASE is required/.test(err.message),
  );
});

test("mysql driver parses all vars", () => {
  const cfg = parseConfig({
    ...baseEnv,
    DB_DRIVER: "mysql",
    MYSQL_HOST: "thor",
    MYSQL_PORT: "3307",
    MYSQL_USER: "kanban",
    MYSQL_PASSWORD: "secret",
    MYSQL_DATABASE: "kanban",
  });
  assert.equal(cfg.db.driver, "mysql");
  assert.deepEqual(cfg.db.mysql, {
    host: "thor",
    port: 3307,
    user: "kanban",
    password: "secret",
    database: "kanban",
  });
});

test("invalid thinking level fails", () => {
  assert.throws(
    () => parseConfig({ ...baseEnv, GROOM_THINKING: "ultra" }),
    /GROOM_THINKING/,
  );
});

test("media/non-media concurrency must be positive integers", () => {
  for (const bad of ["0", "-1", "abc", "2.5"]) {
    assert.throws(
      () => parseConfig({ ...baseEnv, MEDIA_CONCURRENT_TASKS: bad }),
      /MEDIA_CONCURRENT_TASKS/,
      `expected MEDIA_CONCURRENT_TASKS=${bad} to fail`,
    );
    assert.throws(
      () => parseConfig({ ...baseEnv, NON_MEDIA_CONCURRENT_TASKS: bad }),
      /NON_MEDIA_CONCURRENT_TASKS/,
      `expected NON_MEDIA_CONCURRENT_TASKS=${bad} to fail`,
    );
    assert.throws(
      () => parseConfig({ ...baseEnv, AGENT_CONCURRENT_TASKS: bad }),
      /AGENT_CONCURRENT_TASKS/,
      `expected AGENT_CONCURRENT_TASKS=${bad} to fail`,
    );
  }
  const cfg = parseConfig({ ...baseEnv, MEDIA_CONCURRENT_TASKS: "2", NON_MEDIA_CONCURRENT_TASKS: "3" });
  assert.equal(cfg.mediaConcurrentTasks, 2);
  assert.equal(cfg.nonMediaConcurrentTasks, 3);
});

test("AGENT_SLUGS: comma-separated slugs (trimmed, unique); empty/unset = []", () => {
  const cfg = parseConfig({ ...baseEnv, AGENT_SLUGS: "product, analyst ,marketing" });
  assert.deepEqual(cfg.agentSlugs, ["product", "analyst", "marketing"]);
  assert.throws(
    () => parseConfig({ ...baseEnv, AGENT_SLUGS: "product,product" }),
    /duplicate slug/,
  );
  assert.deepEqual(parseAgentSlugs(undefined), []);
  assert.deepEqual(parseAgentSlugs("   "), []);
});

test("parseOwnerModels: alias:model pairs (trimmed); empty/unset = {} (item 15)", () => {
  assert.deepEqual(parseOwnerModels(undefined), {});
  assert.deepEqual(parseOwnerModels(""), {});
  assert.deepEqual(parseOwnerModels("   "), {});
  assert.deepEqual(
    parseOwnerModels("strategist:matrix-copywriter,marketing:matrix-copywriter"),
    { strategist: "matrix-copywriter", marketing: "matrix-copywriter" },
  );
  assert.deepEqual(parseOwnerModels(" strategist : matrix-copywriter , , dylan:coder "), {
    strategist: "matrix-copywriter",
    dylan: "coder",
  });
});

test("parseOwnerModels: malformed entries + duplicate alias fail fast (item 15)", () => {
  assert.throws(() => parseOwnerModels("no-colon"), /malformed/);
  assert.throws(() => parseOwnerModels(":matrix-coder"), /malformed/);
  assert.throws(() => parseOwnerModels("strategist:"), /empty alias or model/);
  assert.throws(() => parseOwnerModels("a:m1,a:m2"), /duplicate alias/);
});

test("parseConfig: KANBAN_OWNER_MODELS lands in cfg.ownerModels (absent → {})", () => {
  const withMap = parseConfig({ ...baseEnv, KANBAN_OWNER_MODELS: "strategist:matrix-copywriter" });
  assert.deepEqual(withMap.ownerModels, { strategist: "matrix-copywriter" });
  assert.deepEqual(parseConfig({ ...baseEnv }).ownerModels, {});
  assert.deepEqual(parseConfig({ ...baseEnv }).ownerModelCosts, {});
});

test("PORT must be a valid port", () => {
  for (const bad of ["0", "70000", "nope"]) {
    assert.throws(() => parseConfig({ ...baseEnv, PORT: bad }), /PORT/, `PORT=${bad}`);
  }
  assert.equal(parseConfig({ ...baseEnv, PORT: "8080" }).server.port, 8080);
});

test("parseDotEnv handles comments, quotes, export prefix, inline comments", () => {
  const vars = parseDotEnv(
    [
      "# full-line comment",
      "",
      "A=plain",
      "B=with space # inline comment",
      "C=\"quoted # not a comment\"",
      "D='single quoted'",
      "export E=exported",
      "not a valid line",
      "F=",
    ].join("\n"),
  );
  assert.deepEqual(vars, {
    A: "plain",
    B: "with space",
    C: "quoted # not a comment",
    D: "single quoted",
    E: "exported",
    F: "",
  });
});

test("loadEnv merges .env under process.env (env wins)", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "ai-kanban-cfg-"));
  try {
    const envFile = path.join(dir, ".env");
    await writeFile(
      envFile,
      ["SHARED=from-file", "ONLY_FILE=1", `SHADOWED=from-file`].join("\n"),
    );
    const saved = process.env.SHADOWED;
    process.env.SHADOWED = "from-env";
    try {
      const env = await loadEnv(envFile);
      assert.equal(env.SHARED, "from-file");
      assert.equal(env.ONLY_FILE, "1");
      assert.equal(env.SHADOWED, "from-env");
    } finally {
      if (saved === undefined) delete process.env.SHADOWED;
      else process.env.SHADOWED = saved;
    }
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test("loadEnv tolerates a missing .env file", async () => {
  const env = await loadEnv("/nonexistent/.env");
  assert.equal(env.PATH, process.env.PATH);
});

// --- boot-time model validation (mocked fetch) ---------------------------

interface MockFetchOpts {
  status?: number;
  body?: unknown;
  text?: string;
  networkError?: Error;
}

function mockFetch(opts: MockFetchOpts, seenUrls: string[] = []): FetchLike {
  return (async (input) => {
    seenUrls.push(String(input));
    if (opts.networkError) throw opts.networkError;
    const body = opts.body !== undefined ? JSON.stringify(opts.body) : (opts.text ?? "");
    return new Response(body, {
      status: opts.status ?? 200,
      headers: { "content-type": "application/json" },
    });
  }) as FetchLike;
}

const bootCfg = { litellm: { baseUrl: "https://llm.example.com/v1", apiKey: "sk-x" }, model: "matrix-coder" };

test("validateModelAtBoot accepts a model served by the proxy", async () => {
  const seen: string[] = [];
  const ids = await validateModelAtBoot(
    bootCfg,
    mockFetch({ body: { data: [{ id: "matrix-coder" }, { id: "other" }] } }, seen),
  );
  assert.deepEqual(ids, ["matrix-coder", "other"]);
  assert.equal(seen[0], "https://llm.example.com/v1/models");
});

test("validateModelAtBoot fails when MODEL is not in the proxy list", async () => {
  await assert.rejects(
    validateModelAtBoot(bootCfg, mockFetch({ body: { data: [{ id: "other" }] } })),
    (err: unknown) =>
      err instanceof ConfigError &&
      /MODEL=matrix-coder is not served/.test(err.message) &&
      /other/.test(err.message),
  );
});

test("validateModelAtBoot fails on HTTP errors", async () => {
  await assert.rejects(
    validateModelAtBoot(bootCfg, mockFetch({ status: 401, text: "invalid key" })),
    /HTTP 401/,
  );
});

test("validateModelAtBoot fails on network errors", async () => {
  await assert.rejects(
    validateModelAtBoot(bootCfg, mockFetch({ networkError: new Error("ECONNREFUSED") })),
    (err: unknown) =>
      err instanceof ConfigError && /cannot reach LiteLLM proxy/.test(err.message),
  );
});

test("validateModelAtBoot fails on invalid JSON", async () => {
  await assert.rejects(
    validateModelAtBoot(bootCfg, mockFetch({ text: "<html>oops</html>" })),
    /invalid JSON/,
  );
});

test("parseUserKeys: name=key pairs (trimmed, order kept)", () => {
  assert.deepEqual(parseUserKeys(undefined), {});
  assert.deepEqual(parseUserKeys(""), {});
  assert.deepEqual(parseUserKeys("  "), {});
  assert.deepEqual(parseUserKeys("chuck=sk-chuck,dylan=sk-dylan"), {
    chuck: "sk-chuck",
    dylan: "sk-dylan",
  });
  assert.deepEqual(parseUserKeys(" chuck = sk-chuck , , dylan=sk-dylan "), {
    chuck: "sk-chuck",
    dylan: "sk-dylan",
  });
});

test("parseUserKeys: malformed entries fail fast", () => {
  assert.throws(() => parseUserKeys("sk-no-name"), /malformed/);
  assert.throws(() => parseUserKeys("chuck="), /empty key/);
  assert.throws(() => parseUserKeys("=sk-no-name"), /malformed|empty name/);
  assert.throws(() => parseUserKeys("chuck=sk-1,chuck=sk-2"), /duplicate name/);
});

test("parseUserKeys: env-var-name references resolve at boot (Phase 13.5)", () => {
  // Save/restore — the test runner's environment may already carry these.
  const saved = {
    chuck: process.env.LITELLM_KEY_CHUCK,
    dylan: process.env.LITELLM_KEY_DYLAN,
    empty: process.env.EMPTY_REF_TEST,
    siri: process.env.SIRI_KEY_SERVICE,
  };
  process.env.LITELLM_KEY_CHUCK = "sk-resolved-chuck";
  process.env.LITELLM_KEY_DYLAN = "sk-resolved-dylan";
  try {
    // MEMORY_USER_KEYS template form: name=ENV_VAR_NAME.
    assert.deepEqual(
      parseUserKeys("chuck=LITELLM_KEY_CHUCK,dylan=LITELLM_KEY_DYLAN"),
      { chuck: "sk-resolved-chuck", dylan: "sk-resolved-dylan" },
    );
    // Mixed: literal keys and references coexist (literal keys start with
    // 'sk-' and never match the env-var pattern).
    assert.deepEqual(
      parseUserKeys("chuck=LITELLM_KEY_CHUCK,other=sk-other"),
      { chuck: "sk-resolved-chuck", other: "sk-other" },
    );
    // Unset reference → fail fast.
    assert.throws(() => parseUserKeys("ghost=NO_SUCH_VAR_XYZ"), /unset or empty/);
    // Empty reference → fail fast.
    process.env.EMPTY_REF_TEST = "";
    assert.throws(() => parseUserKeys("ghost=EMPTY_REF_TEST"), /unset or empty/);
    // Resolved reference that is NOT a LiteLLM key (the shared identity map
    // may carry non-LiteLLM credentials, e.g. the siri service token) →
    // skipped with a warning, not a startup failure.
    process.env.SIRI_KEY_SERVICE = "24d3abcdef00ff94";
    assert.deepEqual(
      parseUserKeys("chuck=LITELLM_KEY_CHUCK,service=SIRI_KEY_SERVICE"),
      { chuck: "sk-resolved-chuck" },
    );
  } finally {
    for (const [k, v] of Object.entries({ LITELLM_KEY_CHUCK: saved.chuck, LITELLM_KEY_DYLAN: saved.dylan, EMPTY_REF_TEST: saved.empty, SIRI_KEY_SERVICE: saved.siri })) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
  }
});

test("parseConfig: USER_KEYS lands in cfg.userKeys (absent → {})", () => {
  const withKeys = parseConfig({ ...baseEnv, USER_KEYS: "chuck=sk-chuck,dylan=sk-dylan" });
  assert.deepEqual(withKeys.userKeys, { chuck: "sk-chuck", dylan: "sk-dylan" });
  assert.deepEqual(parseConfig({ ...baseEnv }).userKeys, {});
});

test("validateUserKeysAtBoot: isolates rejected and transient owner failures", async () => {
  const cfg = {
    litellm: { baseUrl: "https://llm.example.com/v1", apiKey: "sk-service" },
    userKeys: { chuck: "sk-chuck", dylan: "sk-dylan", analyst: "sk-analyst", marketing: "sk-marketing" },
  };
  const statuses = await validateUserKeysAtBoot(cfg, mockFetch({ body: { data: [{ id: "m" }] } }));
  assert.equal(statuses.chuck?.state, "available");

  const failing: FetchLike = (async (_input, init) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const auth = headers.Authorization ?? "";
    if (auth === "Bearer sk-marketing") throw new Error("ECONNREFUSED");
    const status = auth === "Bearer sk-dylan" ? 403 : auth === "Bearer sk-analyst" ? 503 : 200;
    return new Response(status === 200 ? JSON.stringify({ data: [{ id: "m" }] }) : "", {
      status,
      headers: { "content-type": "application/json" },
    });
  }) as FetchLike;
  const isolated = await validateUserKeysAtBoot(cfg, failing);
  assert.equal(isolated.chuck?.state, "available");
  assert.deepEqual(
    { state: isolated.dylan?.state, retryable: isolated.dylan?.retryable, httpStatus: isolated.dylan?.httpStatus },
    { state: "unavailable", retryable: false, httpStatus: 403 },
  );
  assert.deepEqual(
    { state: isolated.analyst?.state, retryable: isolated.analyst?.retryable, httpStatus: isolated.analyst?.httpStatus },
    { state: "unverified", retryable: true, httpStatus: 503 },
  );
  assert.equal(isolated.marketing?.state, "unverified");
  assert.equal(isolated.marketing?.retryable, true);
  // No user keys → no-op.
  assert.deepEqual(await validateUserKeysAtBoot({ litellm: cfg.litellm, userKeys: {} }, mockFetch({})), {});
});

test("parseUserKeys: guests are filtered before env resolution unless explicitly allowed", () => {
  const env = { LITELLM_KEY_CHUCK: "sk-chuck" };
  assert.deepEqual(
    parseUserKeys("chuck=LITELLM_KEY_CHUCK,guest-old=LITELLM_KEY_GUEST_OLD", { env }),
    { chuck: "sk-chuck" },
  );
  assert.deepEqual(
    parseUserKeys("guest-new=LITELLM_KEY_GUEST_NEW", {
      env: { LITELLM_KEY_GUEST_NEW: "sk-guest-new" },
      includeGuestOwners: ["guest-new"],
    }),
    { "guest-new": "sk-guest-new" },
  );
  assert.deepEqual(parseConfig({
    ...baseEnv,
    USER_KEYS: "guest-old=LITELLM_KEY_GUEST_OLD",
  }).userKeys, {});
  const missingOwner = parseConfig({
    ...baseEnv,
    USER_KEYS: "chuck=LITELLM_KEY_RETIRED_CHUCK",
  });
  assert.deepEqual(missingOwner.userKeys, {});
  assert.equal(missingOwner.ownerKeyStatus?.chuck?.state, "unavailable");
  assert.equal(missingOwner.ownerKeyStatus?.chuck?.retryable, false);
});

test("loadConfig reads .env and skips model validation when told", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "ai-kanban-cfg-"));
  const keys = ["LITELLM_BASE_URL", "LITELLM_API_KEY", "MODEL", "MEDIA_CONCURRENT_TASKS", "NON_MEDIA_CONCURRENT_TASKS", "AGENT_CONCURRENT_TASKS", "AGENT_SLUGS", "PORT"];
  const saved: Record<string, string | undefined> = {};
  try {
    for (const k of keys) saved[k] = process.env[k];
    const envFile = path.join(dir, ".env");
    await writeFile(
      envFile,
      [
        "LITELLM_BASE_URL=https://llm.example.com/v1",
        "LITELLM_API_KEY=sk-file",
        "MODEL=file-model",
        "MEDIA_CONCURRENT_TASKS=1",
        "NON_MEDIA_CONCURRENT_TASKS=2",
        "AGENT_CONCURRENT_TASKS=1",
        "AGENT_SLUGS=product,analyst",
        "PORT=4567",
      ].join("\n"),
    );
    const cfg = await loadConfig({ envFile, validateModel: false });
    assert.equal(cfg.model, "file-model");
    assert.equal(cfg.litellm.apiKey, "sk-file");
    assert.equal(cfg.mediaConcurrentTasks, 1);
    assert.equal(cfg.nonMediaConcurrentTasks, 2);
    assert.equal(cfg.server.port, 4567);
    assert.equal(cfg.agentConcurrentTasks, 1);
    assert.deepEqual(cfg.agentSlugs, ["product", "analyst"]);
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
    await rm(dir, { recursive: true, force: true });
  }
});

test("loadConfig validates MODEL against the proxy by default", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "ai-kanban-cfg-"));
  const keys = ["LITELLM_BASE_URL", "LITELLM_API_KEY", "MODEL"];
  const saved: Record<string, string | undefined> = {};
  try {
    for (const k of keys) saved[k] = process.env[k];
    const envFile = path.join(dir, ".env");
    await writeFile(
      envFile,
      [
        "LITELLM_BASE_URL=https://llm.example.com/v1",
        "LITELLM_API_KEY=sk-file",
        "MODEL=good-model",
      ].join("\n"),
    );
    const cfg = await loadConfig({
      envFile,
      fetchImpl: mockFetch({ body: { data: [{ id: "good-model" }] } }),
    });
    assert.equal(cfg.model, "good-model");
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
    await rm(dir, { recursive: true, force: true });
  }
});

// --- model cost rates from /model/info (Grafana's data source) -----------

const modelInfoBody = {
  data: [
    {
      model_name: "matrix-coder",
      model_info: {
        input_cost_per_token: 7.5e-7,
        output_cost_per_token: 4.5e-6,
        cache_creation_input_token_cost: 7.5e-8,
      },
    },
    { model_name: "other", model_info: { input_cost_per_token: 1e-7 } },
  ],
};

test("fetchModelCostRates: per-token rates → $/M for the configured model", async () => {
  const seen: string[] = [];
  const rates = await fetchModelCostRates(bootCfg, mockFetch({ body: modelInfoBody }, seen));
  assert.equal(seen[0], "https://llm.example.com/model/info");
  assert.deepEqual(rates, { input: 0.75, output: 4.5, cacheRead: 0, cacheWrite: 0.075 });
});

test("fetchModelCostRates: baseUrl without /v1 works too", async () => {
  const seen: string[] = [];
  const rates = await fetchModelCostRates(
    { ...bootCfg, litellm: { baseUrl: "https://llm.example.com", apiKey: "sk-x" } },
    mockFetch({ body: modelInfoBody }, seen),
  );
  assert.equal(seen[0], "https://llm.example.com/model/info");
  assert.equal(rates?.input, 0.75);
});

test("fetchModelCostRates: unknown model → undefined (no throw)", async () => {
  const rates = await fetchModelCostRates(bootCfg, mockFetch({ body: { data: [] } }));
  assert.equal(rates, undefined);
});

test("fetchModelCostRates: no costs configured → undefined (no throw)", async () => {
  const rates = await fetchModelCostRates(
    bootCfg,
    mockFetch({ body: { data: [{ model_name: "matrix-coder", model_info: {} }] } }),
  );
  assert.equal(rates, undefined);
});

test("fetchModelCostRates: HTTP error / network error / bad JSON → undefined (no throw)", async () => {
  assert.equal(await fetchModelCostRates(bootCfg, mockFetch({ status: 401, text: "nope" })), undefined);
  assert.equal(
    await fetchModelCostRates(bootCfg, mockFetch({ networkError: new Error("ECONNREFUSED") })),
    undefined,
  );
  assert.equal(await fetchModelCostRates(bootCfg, mockFetch({ text: "<html>oops</html>" })), undefined);
});

test("loadConfig fetches model cost rates alongside model validation", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "ai-kanban-cfg-"));
  const keys = ["LITELLM_BASE_URL", "LITELLM_API_KEY", "MODEL"];
  const saved: Record<string, string | undefined> = {};
  try {
    for (const k of keys) saved[k] = process.env[k];
    const envFile = path.join(dir, ".env");
    await writeFile(
      envFile,
      [
        "LITELLM_BASE_URL=https://llm.example.com/v1",
        "LITELLM_API_KEY=sk-file",
        "MODEL=matrix-coder",
      ].join("\n"),
    );
    const cfg = await loadConfig({
      envFile,
      fetchImpl: (async (input) => {
        const url = String(input);
        if (url.endsWith("/models")) {
          return new Response(JSON.stringify({ data: [{ id: "matrix-coder" }] }), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        return new Response(JSON.stringify(modelInfoBody), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }) as FetchLike,
    });
    assert.deepEqual(cfg.modelCost, { input: 0.75, output: 4.5, cacheRead: 0, cacheWrite: 0.075 });
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
    await rm(dir, { recursive: true, force: true });
  }
});

// --- per-owner pipeline model map (KANBAN_OWNER_MODELS, item 15) -----------

const ownerModelInfo = [
  {
    model_name: "matrix-coder",
    model_info: { input_cost_per_token: 7.5e-7, output_cost_per_token: 4.5e-6 },
  },
  {
    model_name: "matrix-copywriter",
    model_info: { input_cost_per_token: 3e-7, output_cost_per_token: 1.2e-6 },
  },
];

test("validateOwnerModelsAtBoot: known mapped model passes + per-model rates populated", async () => {
  const cfg: Pick<KanbanConfig, "litellm" | "model" | "userKeys" | "ownerModels" | "ownerModelCosts"> = {
    litellm: { baseUrl: "https://llm.example.com/v1", apiKey: "sk-x" },
    model: "matrix-coder",
    userKeys: { strategist: "sk-strategist" },
    ownerModels: { strategist: "matrix-copywriter" },
    ownerModelCosts: {},
  };
  await validateOwnerModelsAtBoot(cfg, ownerModelInfo);
  assert.deepEqual(cfg.ownerModelCosts["matrix-copywriter"], {
    input: 0.3,
    output: 1.2,
    cacheRead: 0,
    cacheWrite: 0,
  });
  // Empty map → no-op (no fetch, no error).
  await validateOwnerModelsAtBoot({ ...cfg, ownerModels: {} }, undefined);
});

test("validateOwnerModelsAtBoot: unknown mapped model fails at boot (not mid-session)", async () => {
  const cfg: Pick<KanbanConfig, "litellm" | "model" | "userKeys" | "ownerModels" | "ownerModelCosts"> = {
    litellm: { baseUrl: "https://llm.example.com/v1", apiKey: "sk-x" },
    model: "matrix-coder",
    userKeys: { strategist: "sk-strategist" },
    ownerModels: { strategist: "ghost-model" },
    ownerModelCosts: {},
  };
  await assert.rejects(
    validateOwnerModelsAtBoot(cfg, ownerModelInfo),
    (err: unknown) =>
      err instanceof ConfigError &&
      /strategist/.test(err.message) &&
      /ghost-model/.test(err.message) &&
      /matrix-coder, matrix-copywriter/.test(err.message),
  );
});

test("validateOwnerModelsAtBoot: alias without a USER_KEYS entry is ignored; /model/info unavailable → skipped", async () => {
  const cfg: Pick<KanbanConfig, "litellm" | "model" | "userKeys" | "ownerModels" | "ownerModelCosts"> = {
    litellm: { baseUrl: "https://llm.example.com/v1", apiKey: "sk-x" },
    model: "matrix-coder",
    userKeys: { strategist: "sk-strategist" },
    ownerModels: { strategist: "matrix-copywriter", ghost: "matrix-coder" },
    ownerModelCosts: {},
  };
  // Stale alias (no USER_KEYS entry) → warned + ignored, not a startup failure.
  await validateOwnerModelsAtBoot(cfg, ownerModelInfo);
  assert.deepEqual(Object.keys(cfg.ownerModelCosts), ["matrix-copywriter"], "ignored alias sets no rates");
  // /model/info unavailable → validation skipped (soft fallback, like the
  // pipeline model's cost rates — the proxy-unreachable case already fails
  // in validateModelAtBoot).
  await validateOwnerModelsAtBoot(cfg, undefined);
});

test("loadConfig: an unknown KANBAN_OWNER_MODELS model fails at boot", async () => {
  const dir = await mkdtemp(path.join(tmpdir(), "ai-kanban-cfg-"));
  const keys = ["LITELLM_BASE_URL", "LITELLM_API_KEY", "MODEL", "USER_KEYS", "KANBAN_OWNER_MODELS"];
  const saved: Record<string, string | undefined> = {};
  try {
    for (const k of keys) saved[k] = process.env[k];
    const envFile = path.join(dir, ".env");
    await writeFile(
      envFile,
      [
        "LITELLM_BASE_URL=https://llm.example.com/v1",
        "LITELLM_API_KEY=sk-file",
        "MODEL=matrix-coder",
        "USER_KEYS=strategist=sk-strategist",
        "KANBAN_OWNER_MODELS=strategist:ghost-model",
      ].join("\n"),
    );
    await assert.rejects(
      loadConfig({
        envFile,
        fetchImpl: (async (input) => {
          const url = String(input);
          if (url.endsWith("/models")) {
            return new Response(JSON.stringify({ data: [{ id: "matrix-coder" }] }), {
              status: 200,
              headers: { "content-type": "application/json" },
            });
          }
          return new Response(JSON.stringify(modelInfoBody), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }) as FetchLike,
      }),
      (err: unknown) => err instanceof ConfigError && /ghost-model/.test(err.message),
    );
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
    await rm(dir, { recursive: true, force: true });
  }
});
