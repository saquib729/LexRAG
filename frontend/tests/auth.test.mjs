import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { basename, join } from "node:path";
import { build } from "vite";
import react from "@vitejs/plugin-react";
import { chromium, webkit } from "playwright-core";

// Bundle the real frontend and SDK with fake configuration. Every browser
// request is fulfilled in memory or blocked, including fonts and API calls.
const origin = "https://lexrag.test";
const authOrigin = "https://auth.example.test";
const user = { id: "fixture", email: "reader@example.test" };
const link = "#access_token=fixture&refresh_token=mock&token_type=bearer&expires_in=3600&type=recovery";
const assets = new Map();
let browser;

before(async () => {
  const result = await build({
    configFile: false,
    envFile: false,
    plugins: [react()],
    logLevel: "error",
    define: {
      "import.meta.env.VITE_SUPABASE_URL": JSON.stringify(authOrigin),
      "import.meta.env.VITE_SUPABASE_ANON_KEY": JSON.stringify("test-only"),
      "import.meta.env.VITE_API_URL": JSON.stringify(origin),
    },
    build: { write: false },
  });
  for (const file of result.output) {
    assets.set("/" + file.fileName, file.code ?? file.source);
  }
  browser = process.env.BROWSER_CHANNEL === "webkit"
    ? await webkit.launch()
    : await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "chrome" });
});

after(async () => browser?.close());

async function fixture(t, options = {}) {
  const context = await browser.newContext({ serviceWorkers: "block", ...options.context });
  const page = await context.newPage();
  page.setDefaultTimeout(4500);
  const failures = [];
  page.on("pageerror", (error) => failures.push(error.name));
  t.after(async () => {
    await context.close();
    assert.deepEqual(failures, []);
  });
  const oldPassword = randomUUID();
  const newPassword = randomUUID();
  const saved = { session_id: "saved", title: "Saved conversation" };
  const created = [];
  const calls = { created, prompts: [], recover: 0, update: 0, chat: 0, logout: [], verify: 0 };
  let updated = false;
  let deleted = false;
  await context.route("**/*", async (route) => {
    const req = route.request();
    const { pathname, searchParams, origin: host } = new URL(req.url());
    const path = pathname === "/" ? "/index.html" : pathname;
    const method = req.method();
    if (options.fonts && (host === "https://fonts.googleapis.com" || host === "https://fonts.gstatic.com")) {
      const css = host.includes("googleapis");
      return route.fulfill({ contentType: css ? "text/css" : "font/ttf",
        headers: { "Access-Control-Allow-Origin": "*" },
        body: await readFile(join(options.fonts, css ? "fonts.css" : basename(path))) });
    }
    if (host === origin && assets.has(path)) {
      const mime = { js: "text/javascript", css: "text/css", html: "text/html" };
      return route.fulfill({ contentType: mime[path.split(".").at(-1)], body: assets.get(path) });
    }
    const json = (body, status = 200) => route.fulfill({ status, json: body });
    const fail = (code, status = 400, msg = code) => json({ error_code: code, msg }, status);
    if (host === authOrigin) {
      if (path === "/auth/v1/signup" && method === "POST") return json(user);
      if (path === "/auth/v1/token") {
        const { email, password } = req.postDataJSON();
        if (email !== user.email || password !== (updated ? newPassword : oldPassword)) {
          return fail("invalid_credentials", 400, "Invalid login credentials");
        }
        return json({ user, access_token: "fixture", refresh_token: "mock", expires_in: 3600, token_type: "bearer" });
      }
      if (path === "/auth/v1/recover") {
        calls.recover++;
        calls.redirect = searchParams.get("redirect_to");
        calls.email = req.postDataJSON().email;
        if (options.limit) return fail("over_email_send_rate_limit", 429);
        if (options.unknown) return fail("user_not_found");
        if (options.offline) return route.abort();
        return json({});
      }
      if (path === "/auth/v1/logout") {
        calls.logout.push(searchParams.get("scope"));
        if (options.logoutOffline) return route.abort();
        return json({});
      }
      if (path === "/auth/v1/authorize" && searchParams.get("provider") === "google") {
        calls.oauth = searchParams.get("redirect_to");
        // A separate navigation keeps the callback inside the route mock.
        const target = origin + "/" + link.replace("&type=recovery", "");
        return route.fulfill({
          contentType: "text/html",
          body: `<script>location.replace(${JSON.stringify(target)})</script>`,
        });
      }
      if (path === "/auth/v1/reauthenticate") {
        calls.verify++;
        return json({});
      }
      if (path === "/auth/v1/user" && method === "GET") {
        if (options.offline) return route.abort();
        return options.invalid ? fail("bad_jwt", 401) : json(options.callbackUser ?? user);
      }
      if (path === "/auth/v1/user" && method === "PUT") {
        calls.update++;
        const { password, nonce, current_password } = req.postDataJSON();
        if (req.headers().authorization !== "Bearer fixture") return fail("bad_jwt", 401);
        if (options.verify && !nonce) return fail("reauthentication_needed");
        if (options.verify && nonce !== "123456") return fail("reauthentication_not_valid");
        if (options.current && current_password !== oldPassword) return fail("current_password_required");
        if (password !== newPassword) return fail("weak_password", 422, "Use at least 12 characters.");
        updated = true;
        return json(user);
      }
      failures.push(path);
    }
    if (host === origin && /^\/(sessions|agent|users)/.test(path)) {
      calls.chat++;
      if (path === "/sessions" && method === "POST") {
        const item = { session_id: randomUUID(), title: req.postDataJSON().query };
        if (options.delay) await options.delay;
        created.unshift(item);
        return json(item);
      }
      if (path === "/sessions") return json(deleted ? created : [...created, saved]);
      if (path === "/agent/chat") {
        calls.prompts.push(req.postDataJSON());
        if (options.expired) return json({}, 401);
        if (options.failChat) return route.abort();
      }
      if (path === "/sessions/saved/messages") return json(options.history ?? [{ role: "user", content: "Saved message" }]);
      if (path === "/sessions/saved" && method === "PATCH") {
        saved.title = req.postDataJSON().title;
        return json(saved);
      }
      if (path === "/sessions/saved" && method === "DELETE") {
        deleted = true;
        return json({});
      }
      if (path === "/agent/chat") return route.fulfill({
        contentType: "text/event-stream",
        body: (options.events || [["message", { text: "Mock reply" }]])
          .map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`).join(""),
      });
      if (path === "/users/sync") return json({});
      failures.push(path);
    }
    return route.abort();
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  const field = (name) => page.getByLabel(name, { exact: true });
  const see = (text) => page.getByText(text, { exact: true }).first().waitFor();
  async function login(password = oldPassword) {
    await field("Email").fill(user.email);
    await field("Password").fill(password);
    await button("Log in").click();
  }
  async function fillPasswords(value = newPassword) {
    await field("New Password").fill(value);
    await field("Confirm New Password").fill(value);
  }
  return { page, button, field, see, calls, login, fillPasswords, newPassword, oldPassword };
}

test("the library lists 42 Acts and filters both Income-tax Acts separately", async (t) => {
  const { page, login, field, see } = await fixture(t);
  await page.goto(origin);
  await login();
  await page.getByRole("button", { name: /Acts in corpus/ }).click();
  await see("42 acts");
  const cards = page.getByRole("dialog").locator(".act-card");
  assert.equal(new Set(await cards.allTextContents()).size, 42);
  await field("Search acts in corpus").fill("income-tax");
  await see("2 matches");
  assert.deepEqual(await cards.allTextContents(), ["Income-tax Act, 1961", "Income-tax Act, 2025"]);
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "hidden" });
});

test("search details use the reported count and match tool results by run ID", async (t) => {
  const { page, login, field, button, see } = await fixture(t, { events: [
    ["phase", { phase: "intent", status: "complete" }],
    ["phase", { phase: "rag", status: "running" }],
    ["phase", { phase: "rag", status: "complete", count: 2 }],
    ["thinking_start", { tool: "get_section", id: "one" }],
    ["thinking_start", { tool: "get_section", id: "two" }],
    ["thinking_end", { tool: "get_section", id: "two", status: "empty" }],
    ["thinking_end", { tool: "get_section", id: "one", status: "complete" }],
    ["message", { text: "Mock reply" }],
  ] });
  await page.goto(origin);
  await login();
  await button("Saved conversation").click();
  await see("Saved message");
  await field("Ask a legal question").fill("Search the library");
  await button("Send prompt").click();
  await see("Mock reply");
  await see("Search details");
  await see("Found 2 matching sections");
  assert.deepEqual(await page.locator(".thinking-item strong").allTextContents(), [
    "Question processed", "Found 2 matching sections", "Read section", "Read section (no matches)",
  ]);
});

test("skipped, failed and empty searches never show a successful match", async (t) => {
  const options = {};
  const { page, login, field, button, see } = await fixture(t, options);
  await page.goto(origin);
  await login();
  await button("Saved conversation").click();
  await see("Saved message");
  for (const [status, label] of [
    ["skipped", "Initial search skipped for this question"],
    ["failed", "Legal search unavailable"],
    ["empty", "No matching sections in the initial search"],
  ]) {
    const intent = status === "skipped" ? "complete" : "fallback";
    options.events = [
      ["phase", { phase: "intent", status: intent }],
      ["phase", { phase: "rag", status, count: 0 }],
      ["message", { text: `Reply ${status}` }],
    ];
    await field("Ask a legal question").fill(status);
    await button("Send prompt").click();
    await see(`Reply ${status}`);
    await see(label);
    if (intent === "fallback") await see("Using the original question for search");
    const search = page.locator(".thinking-item").filter({ hasText: label });
    assert.equal(await search.getByRole("img").getAttribute("aria-label"), status);
  }
  assert.equal(await page.getByText(/Found \d+ matching section/).count(), 0);
});

test("login, change, validate, log back in and preserve the active conversation", async (t) => {
  const { page, button, field, see, calls, login, fillPasswords, newPassword } = await fixture(t);
  await page.goto(origin);
  await login();
  await button("Saved conversation").click();
  await see("Saved message");
  await page.reload();
  await see("Saved message");
  await button("Change Password").click();
  await field("New Password").waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "hidden" });
  assert.ok(await button("Change Password").evaluate((el) => document.activeElement === el));
  await button("Change Password").click();
  await field("New Password").fill("abc");
  await button("Save Password").click();
  await see("Enter at least 8 characters.");
  await field("New Password").fill(newPassword);
  await button("Show New Password").click();
  assert.equal(await field("New Password").getAttribute("type"), "text");
  await button("Hide New Password").click();
  await button("Save Password").click();
  await see("Passwords do not match.");
  assert.equal(calls.update, 0);
  await fillPasswords("Shorter-10");
  await button("Save Password").click();
  await see("Use at least 12 characters.");
  await fillPasswords();
  await button("Save Password").click();
  await see("Password updated successfully.");
  await see("Saved message");
  assert.ok(await page.evaluate((value) => [localStorage, sessionStorage].every(
    (store) => !JSON.stringify(store).includes(value),
  ), newPassword));
  assert.deepEqual(calls.logout, []);
  await button("Log out").click();
  await login();
  await see("Invalid login credentials");
  await login(newPassword);
  await see("Saved message");
});

test("forgot password, recovery before chat, refresh, reset, local sign-out and new login", async (t) => {
  const { page, button, field, see, calls, login, fillPasswords, newPassword } = await fixture(t);
  await page.goto(origin);
  await button("Forgot Password?").click();
  await field("Registered email address").fill(user.email);
  await button("Send Reset Link").click();
  await see(/If an account exists/);
  assert.equal(calls.redirect, origin);
  assert.equal(calls.email, user.email);
  assert.equal(calls.recover, 1);
  assert.ok(await button(/Resend in/).isDisabled());
  await page.goto("about:blank");
  await page.goto(origin + "/" + link);
  await field("New Password").waitFor();
  assert.equal(new URL(page.url()).hash, "");
  await page.reload();
  await fillPasswords();
  await page.locator("form").evaluate((form) => {
    form.requestSubmit();
    form.requestSubmit();
  });
  await see(/Password reset successfully/);
  assert.equal(calls.update, 1);
  assert.deepEqual(calls.logout, ["local"]);
  assert.equal(calls.chat, 0);
  await login(newPassword);
  await see("Saved conversation");
});

test("dashboard recovery takes priority over an existing login, including across tabs", async (t) => {
  const { page, login, see, field, calls, fillPasswords } = await fixture(t);
  await page.goto(origin);
  await login();
  await see("Saved conversation");
  await page.waitForLoadState("networkidle");
  const before = calls.chat;
  const recovery = await page.context().newPage();
  await recovery.goto(origin + "/" + link);
  await field("New Password").waitFor();
  await recovery.getByLabel("New Password", { exact: true }).waitFor({ timeout: 4500 });
  await page.reload();
  await field("New Password").waitFor();
  assert.equal(calls.chat, before);
  assert.equal(calls.update, 0);
  await fillPasswords();
  await page.getByRole("button", { name: "Reset Password", exact: true }).click();
  await see(/Password reset successfully/);
  await recovery.getByText("Welcome back").waitFor({ timeout: 4500 });
  assert.equal(calls.chat, before);
});

test("recovery validation distinguishes an offline callback from an expired link", async (t) => {
  const { page, see, button, calls } = await fixture(t, { offline: true });
  await page.goto(origin + "/" + link);
  await see("Could not verify link");
  assert.equal(page.url(), origin + "/");
  await button("Back to Login").click();
  await see("Welcome back");
  assert.equal(calls.chat, 0);
});

test("changing recovery accounts in another tab clears pending password input", async (t) => {
  const options = {};
  const { page, fillPasswords, field, see, calls } = await fixture(t, options);
  await page.goto(origin + "/" + link);
  await fillPasswords();
  options.callbackUser = { id: "second", email: "second@example.test" };
  const other = await page.context().newPage();
  await other.goto(origin + "/" + link);
  await see(/second@example.test/);
  assert.ok(!(await field("New Password").inputValue()));
  assert.ok(!(await field("Confirm New Password").inputValue()));
  assert.equal(calls.update, 0);
  assert.equal(calls.chat, 0);
});

test("expired, incomplete and rejected links never reset the existing session", async (t) => {
  const { page, login, see, calls, button } = await fixture(t, { invalid: true });
  await page.goto(origin);
  await login();
  await see("Saved conversation");
  for (const suffix of [
    "#error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid+or+has+expired",
    "?error_code=otp_expired",
    "#type=recovery",
    link,
  ]) {
    await page.goto("about:blank");
    await page.goto(origin + "/" + suffix);
    await see("Reset link unavailable");
    assert.equal(await button("Reset Password").count(), 0);
    assert.equal(page.url(), origin + "/");
    await button("Back to LexRAG").click();
    await see("Saved conversation");
  }
  assert.deepEqual(calls.logout, []);
  assert.equal(calls.update, 0);
  await page.goto("about:blank");
  await page.goto(origin + "/" + link);
  await page.getByLabel("Registered email address").fill(user.email);
  await button("Send Reset Link").click();
  await see(/If an account exists/);
});

test("throttling survives switching forms, duplicate submissions and network failures", async (t) => {
  const options = { offline: true };
  const { page, button, field, see, calls } = await fixture(t, options);
  await page.goto(origin);
  await button("Forgot Password?").click();
  await field("Registered email address").fill(user.email);
  await button("Send Reset Link").click();
  await see(/Check your connection/);
  options.offline = false;
  options.limit = true;
  await page.locator("form").evaluate((form) => {
    form.requestSubmit();
    form.requestSubmit();
  });
  await see(/Too many requests/);
  assert.equal(calls.recover, 2);
  await button("Back to Login").click();
  await button("Forgot Password?").click();
  assert.ok(await button(/Resend in/).isDisabled());
  await page.clock.install();
  await page.clock.fastForward(61000);
  await button("Send Reset Link").waitFor();
  options.limit = false;
  options.unknown = true;
  await field("Registered email address").fill("unknown@example.test");
  await button("Send Reset Link").click();
  await see(/If an account exists/);
  assert.equal(calls.recover, 3);
});

test("extra verification is requested only on demand and accepts a corrected code", async (t) => {
  const { page, login, button, field, fillPasswords, see, calls } = await fixture(t, { verify: true });
  await page.goto(origin);
  await login();
  await button("Change Password").click();
  await fillPasswords();
  await button("Save Password").click();
  await see(/Verify your identity/);
  assert.equal(calls.verify, 0);
  await button("Send verification code").click();
  await see(/Enter the code sent/);
  assert.equal(calls.verify, 1);
  await field("Verification code").fill("111111");
  await button("Save Password").click();
  await see(/Invalid or expired code/);
  await field("Verification code").fill("123456");
  await button("Save Password").click();
  await see("Password updated successfully.");
  assert.deepEqual(calls.logout, []);
});

test("a current-password policy offers recovery and accepts the current password", async (t) => {
  const { page, login, button, field, fillPasswords, see, oldPassword } = await fixture(t, { current: true });
  await page.goto(origin);
  await login();
  await button("Change Password").click();
  assert.equal(await field("Current Password").count(), 0);
  await fillPasswords();
  await button("Save Password").click();
  await button("Request a new reset link").click();
  assert.equal(await field("Registered email address").inputValue(), user.email);
  await button("Back").click();
  await fillPasswords();
  await field("Current Password").fill(oldPassword);
  await button("Save Password").click();
  await see("Password updated successfully.");
});

test("mobile dialog, cancellation, Google callback and saved chat actions", async (t) => {
  const { page, button, field, see, calls } = await fixture(t);
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto(origin);
  await button("Continue with Google").click();
  await button("Open navigation").click();
  await button("Change Password").click();
  await field("New Password").waitFor();
  assert.equal(calls.oauth, origin);
  assert.ok(await field("New Password").evaluate((input) => document.activeElement === input));
  assert.ok(await page.getByRole("dialog", { name: "Change Password" }).evaluate((el) => el.scrollWidth <= el.clientWidth));
  await button("Cancel").click();
  assert.equal(calls.update, 0);
  await page.setViewportSize({ width: 1280, height: 800 });
  await button("Saved conversation").click();
  await see("Saved message");
  await field("Ask a legal question").fill("Test prompt");
  await button("Send prompt").click();
  await see("Mock reply");
  await button("Conversation options for Saved conversation").click();
  await page.getByRole("menuitem", { name: "Rename" }).click();
  await field("Rename Saved conversation").fill("Renamed fixture");
  await page.keyboard.press("Enter");
  await see("Conversation renamed.");
  await button("Conversation options for Renamed fixture").click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await see("Conversation deleted.");
  assert.equal(await button("Renamed fixture").count(), 0);
});

test("a failed logout request still clears the local recovery session", async (t) => {
  const { page, button, see, fillPasswords, calls } = await fixture(t, { logoutOffline: true });
  await page.goto(origin + "/" + link);
  await fillPasswords();
  await button("Reset Password").click();
  await see(/server sign-out could not be confirmed/);
  await page.reload();
  await see("Welcome back");
  assert.equal(calls.chat, 0);
  assert.equal(calls.update, 1);
});

// Mobile navigation uses the same signed-in fixture as the desktop flows.
const mobileContext = {
  viewport: { width: 390, height: 844 },
  hasTouch: true,
  isMobile: true,
  reducedMotion: "reduce",
};

test("drawer handles outside taps, focus, nested Escape, rename and chat selection", async (t) => {
  const { page, login, button, field, see } = await fixture(t, { context: mobileContext });
  await page.goto(origin);
  await login();
  const open = button("Open navigation");
  const drawer = page.getByRole("dialog", { name: "Navigation", exact: true });
  await open.waitFor();
  assert.equal(await drawer.count(), 0);
  await open.tap();
  await drawer.waitFor();
  assert.ok(await drawer.evaluate((el) => el.contains(document.activeElement)));
  await page.keyboard.press("Tab");
  assert.ok(await drawer.evaluate((el) => el.contains(document.activeElement)));
  await page.keyboard.press("Escape");
  await drawer.waitFor({ state: "hidden" });
  assert.ok(await open.evaluate((el) => document.activeElement === el));

  await open.tap();
  await page.touchscreen.tap(380, 270);
  await drawer.waitFor({ state: "hidden" });
  await open.tap();
  const options = button("Conversation options for Saved conversation");
  await options.tap();
  await page.keyboard.press("Escape");
  assert.ok(await options.evaluate((el) => document.activeElement === el));
  await options.tap();
  await page.getByRole("menuitem", { name: "Rename" }).tap();
  await field("Rename Saved conversation").fill("Research notes");
  await page.keyboard.press("Enter");
  await see("Conversation renamed.");
  await button("Conversation options for Research notes").tap();
  await page.getByRole("menuitem", { name: "Delete" }).tap();
  await page.getByRole("dialog", { name: "Delete chat?" }).waitFor();
  await page.keyboard.press("Escape");
  await button("Research notes").tap();
  await see("Saved message");
  assert.equal(await drawer.count(), 0);
  await open.tap();
  await page.locator(".new-chat").tap();
  await see("What can I help you research?");
  assert.equal(await drawer.count(), 0);

  await page.setViewportSize({ width: 1366, height: 768 });
  await button("Collapse sidebar").click();
  await button("Expand sidebar").waitFor();
  assert.equal(await page.locator(".sidebar").count(), 0);
  await button("Expand sidebar").click();
  await button("Research notes").waitFor();
  await page.setViewportSize(mobileContext.viewport);
  await open.waitFor();
  assert.equal(await drawer.count(), 0);
});

const sizes = [
  [320, 568], [360, 800], [375, 812], [390, 844], [393, 873],
  [412, 915], [430, 932], [768, 1024], [1024, 1366],
  [1366, 768], [1920, 1080],
];

async function rotateTo(page, width, height) {
  await page.setViewportSize({ width, height });
  await page.waitForFunction(([w, h]) => innerWidth === w && innerHeight === h &&
    Math.abs(parseFloat(document.documentElement.style.getPropertyValue("--view-height")) - h) <= 1,
    [width, height]);
}

async function checkWidths(page, label) {
  const overflow = await page.evaluate(() => {
    const nodes = document.querySelectorAll(
      "html, body, .auth-shell, .auth-card, .app-shell, .sidebar, .session-row, .topbar, " +
      ".message-scroll, .markdown-content, .composer, dialog[open], .corpus-modal, .delete-modal",
    );
    return [...nodes].filter((el) => el.scrollWidth > el.clientWidth + 1)
      .map((el) => [el.className || el.tagName, el.scrollWidth, el.clientWidth]);
  });
  assert.deepEqual(overflow, [], label);
}

const reference = "CaseReference".repeat(24);
const wideResponse = [
  "A long answer.\n\n".repeat(50), "## A lengthy reference", reference, "", "https://example.test/" + reference,
  "", "| Act | Part | Section | Schedule | Article | Reference |",
  "| --- | --- | --- | --- | --- | --- |",
  "| Contract | I | 10 | A | B | " + reference + " |",
  "", "```text", reference, "```",
].join("\n");

for (const touch of [true, false]) {
  test(`portrait and landscape chat widths, Markdown and composer (${touch ? "touch" : "desktop"})`, async (t) => {
    const { page, login, button, field } = await fixture(t, {
      context: touch ? mobileContext : {},
      history: [{ role: "user", content: reference }, { role: "agent", content: wideResponse }],
    });
    await page.goto(origin);
    await login();
    if (touch) await button("Open navigation").tap();
    await button("Saved conversation").click();
    await page.locator(".table-scroll table").waitFor();
    const input = field("Ask a legal question");
    for (const [w, h] of touch ? sizes.slice(0, 9) : sizes.slice(9)) {
      for (const [width, height] of [[w, h], [h, w]]) {
        const size = width + "x" + height;
        await rotateTo(page, width, height);
        await button(width <= 960 ? "Open navigation" : "Collapse sidebar").waitFor();
        await checkWidths(page, size);
        const boxes = await page.evaluate(() => {
          const rect = (s) => document.querySelector(s).getBoundingClientRect();
          return {
            panel: rect(".chat-panel").width,
            overlap: rect(".message-scroll").bottom - rect(".composer").top,
            send: rect(".send-button").bottom,
            controls: rect(".send-button").width,
          };
        });
        assert.equal(boxes.panel, width <= 960 ? width : width - 278, size);
        assert.ok(boxes.overlap <= 0 && boxes.send <= height && boxes.send > height - 100, size);
        if (touch) assert.ok(boxes.controls >= 44, size);
        for (const selector of ["pre", ".table-scroll"]) {
          const scrolled = await page.locator(selector).evaluate((el) => {
            el.scrollLeft = 50;
            return el.scrollLeft > 0;
          });
          assert.ok(scrolled, selector + " should scroll at " + size);
        }
        const start = await input.boundingBox();
        await input.fill("One\nTwo\nThree\nFour\nFive\nSix");
        assert.ok((await input.boundingBox()).height > start.height, size);
        assert.ok((await button("Send prompt").boundingBox()).y < height, size);
        await input.fill("");
        assert.equal((await input.boundingBox()).height, start.height, size);
      }
    }
    await page.locator(".message-scroll").evaluate((el) => { el.scrollTop = 0; });
    await button("Scroll to bottom").click();
    await page.waitForFunction(() => {
      const el = document.querySelector(".message-scroll");
      return el.scrollHeight - el.clientHeight - el.scrollTop <= 1;
    });
  });
}

test("auth and dialogs remain reachable at narrow, short and keyboard-reduced sizes", async (t) => {
  const { page, login, button, field, see } = await fixture(t, { context: mobileContext });
  await page.goto(origin);
  await button("Log in").waitFor();
  for (const [w, h] of sizes) {
    for (const [width, height] of [[w, h], [h, w]]) {
      await rotateTo(page, width, height);
      await checkWidths(page, "Login " + width + "x" + height);
    }
  }
  await rotateTo(page, 320, 568);
  await button("New to LexRAG? Create an account").tap();
  await checkWidths(page, "registration");
  await field("Email").fill(user.email);
  await field("Password").fill(randomUUID());
  await button("Sign up").tap();
  await see("Check your email to confirm your account, then log in.");
  await checkWidths(page, "verification");
  await button("Already have an account? Log in").tap();
  await button("Forgot Password?").tap();
  await checkWidths(page, "forgot");
  await button("Back to Login").tap();
  await login();
  await rotateTo(page, 568, 320);
  await button("Open navigation").tap();
  await page.getByRole("button", { name: /Acts in corpus/ }).tap();
  await field("Search acts in corpus").fill("income-tax");
  await see("Income-tax Act, 2025");
  await checkWidths(page, "library");
  await button("Close corpus library").tap();
  await button("Change Password").tap();
  await checkWidths(page, "password dialog");
  await button("Cancel").tap();
  await button("Close navigation").tap();

  await rotateTo(page, 390, 844);
  await field("Ask a legal question").tap();
  await field("Ask a legal question").fill("Line one");
  await page.keyboard.press("Enter");
  assert.equal(await field("Ask a legal question").inputValue(), "Line one\n");
  await page.evaluate(() => {
    const view = window.visualViewport;
    Object.defineProperty(view, "height", { value: 330, configurable: true });
    Object.defineProperty(view, "offsetTop", { value: 44, configurable: true });
    view.dispatchEvent(new Event("resize"));
  });
  await page.waitForFunction(() => document.querySelector(".app-shell").clientHeight === 330);
  const box = await button("Send prompt").boundingBox();
  assert.ok(box.y >= 44 && box.y + box.height <= 374);
  await checkWidths(page, "visual viewport");
  await page.goto("about:blank");
  await page.goto(origin + "/" + link);
  await button("Reset Password").waitFor();
  await rotateTo(page, 320, 568);
  await checkWidths(page, "reset");
  await rotateTo(page, 568, 320);
  await checkWidths(page, "landscape reset");
});

test("streaming follows new text until the reader scrolls up", async (t) => {
  const { page, button, login, see, field } = await fixture(t, { context: mobileContext });
  await page.goto(origin);
  await login();
  await button("Open navigation").tap();
  await button("Saved conversation").tap();
  await see("Saved message");
  // Feed the actual SSE reader one partial answer at a time, without a server.
  await page.evaluate(() => {
    const fetch = window.fetch.bind(window);
    window.fetch = (url, init) => {
      if (new URL(url, location.href).pathname !== "/agent/chat") return fetch(url, init);
      const stream = new ReadableStream({
        start(controller) {
          window.emitChunk = (text, done) => {
            const packet = "event: message\ndata: " + JSON.stringify({ text }) + "\n\n";
            controller.enqueue(new TextEncoder().encode(packet));
            if (done) controller.close();
          };
        },
      });
      return Promise.resolve(new Response(stream, { headers: { "Content-Type": "text/event-stream" } }));
    };
  });
  await field("Ask a legal question").fill("Explain these sections.");
  await button("Send prompt").tap();
  await see("Researching…");
  await page.waitForFunction(() => !!window.emitChunk);
  await page.evaluate(() => window.emitChunk("First part.\n\n".repeat(45) + "First end\n\n"));
  await see("First end");
  const pinned = () => {
    const el = document.querySelector(".message-scroll");
    return el.scrollHeight - el.clientHeight - el.scrollTop <= 1;
  };
  await page.waitForFunction(pinned);
  const scroll = page.locator(".message-scroll");
  await scroll.evaluate((el) => { el.scrollTop = 100; });
  await button("Scroll to bottom").waitFor();
  await page.evaluate(() => window.emitChunk("Next part.\n\n".repeat(15) + "Second end\n\n"));
  await see("Second end");
  assert.equal(await scroll.evaluate((el) => el.scrollTop), 100);
  await button("Scroll to bottom").tap();
  await page.waitForFunction(pinned);
  await page.evaluate(() => window.emitChunk("Final part.\n\n".repeat(10) + "Finished", true));
  await see("Finished");
  await see("Search details");
  await page.waitForFunction(pinned);
});

test("a late creation cannot switch the selected chat or replace a manual rename", async (t) => {
  const { promise, resolve } = Promise.withResolvers();
  const { login, page, button, field, see, calls } = await fixture(t, { delay: promise });
  await page.goto(origin);
  await login();
  await field("Ask a legal question").fill("Parked car damage");
  const sent = page.waitForRequest(r => r.url() === origin + "/sessions" && r.method() === "POST");
  await button("Send prompt").click();
  await sent;
  await button("Saved conversation").click();
  await see("Saved message");
  await button("Conversation options for Saved conversation").click();
  await page.getByRole("menuitem", { name: "Rename" }).click();
  await field("Rename Saved conversation").fill("Manual title");
  await page.keyboard.press("Enter");
  await see("Conversation renamed.");
  resolve();
  await page.waitForTimeout(100);
  assert.equal(calls.created.length, 1);
  assert.equal(calls.prompts.length, 0);
  await see("Saved message");
  await page.reload();
  await see("Saved message");
  await button("Manual title").waitFor();
});

test("a double submit creates one thread and follow-up uses its ID", async (t) => {
  const { login, page, field, see, calls } = await fixture(t);
  await page.goto(origin);
  await login();
  const input = field("Ask a legal question");
  await input.fill("Parked car damage");
  await input.evaluate(el => { el.form.requestSubmit(); el.form.requestSubmit(); });
  await see("Mock reply");
  await input.fill("Which statute?");
  await page.getByRole("button", { name: "Send prompt" }).click();
  await page.getByText("Mock reply", { exact: true }).nth(1).waitFor();
  assert.equal(calls.created.length, 1);
  assert.deepEqual(calls.prompts.map(p => p.thread_id), Array(2).fill(calls.created[0].session_id));
});

test("chat network failure releases composer and leaves visible feedback", async (t) => {
  const { login, page, button, field, see } = await fixture(t, { failChat: true });
  await page.goto(origin);
  await login();
  await field("Ask a legal question").fill("Traffic rules");
  await button("Send prompt").click();
  await see("I couldn’t complete that request.");
  await field("Ask a legal question").fill("Try again");
  assert.ok(await button("Send prompt").isEnabled());
});

// Optional portfolio capture. No real identity, mailbox, keys or legal conversation.
if (process.env.LEXRAG_CAPTURE) test("portfolio walkthrough", async (t) => {
  const out = process.env.LEXRAG_CAPTURE;
  const viewport = { width: 1440, height: 900 };
  const { page, button, login, see } = await fixture(t, {
    context: { viewport, recordVideo: { dir: out, size: viewport } },
    fonts: process.env.LEXRAG_FONTS,
    history: [
      { role: "user", content: "Where should I start researching a breach of contract?" },
      { role: "agent", content: [
        "## Breach of contract", "Start with the **Indian Contract Act, 1872**. These section headings can guide your reading.",
        "", "| Provision | Research topic |", "| --- | --- |", "| Section 10 | What agreements are contracts |",
        "| Section 73 | Compensation for loss or damage caused by breach of contract |", "",
        "**Research checklist**", "- Read the complete section and its illustrations.",
        "- Check the current text on India Code before relying on it.", "", "Illustrative research example · Not legal advice.",
      ].join("\n") },
    ],
  });
  async function shot(name) {
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(850);
    await page.screenshot({ path: join(out, name + ".png"), animations: "disabled" });
    await page.waitForTimeout(700);
  }
  await page.goto(origin);
  await button("Log in").waitFor();
  await shot("login");
  await button("New to LexRAG? Create an account").click();
  await shot("registration");
  await button("Already have an account? Log in").click();
  await login();
  await button("Saved conversation").waitFor();
  await shot("dashboard");
  await button("Saved conversation").click();
  await page.locator(".table-scroll table").waitFor();
  await shot("research");
  await page.getByRole("button", { name: /Acts in corpus/ }).click();
  await see("42 acts");
  await shot("library");
  await button("Close corpus library").click();
  await button("Change Password").click();
  await shot("password");
  await button("Cancel").click();
  await button("Conversation options for Saved conversation").click();
  await page.getByRole("menuitem", { name: "Rename" }).click();
  await shot("rename");
  await page.keyboard.press("Escape");
  await button("Conversation options for Saved conversation").click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await shot("delete");
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot("mobile");
  await button("Open navigation").click();
  await shot("drawer");
});

for (const expired of [true, false]) {
  test(expired ? "expired API session explains login" : "empty SSE cannot look successful", async (t) => {
    const { page, login, button, field, see } = await fixture(t, { expired, events: [] });
    await page.goto(origin);
    await login();
    await field("Ask a legal question").fill("Traffic rules");
    await button("Send prompt").click();
    await see(expired ? "Your session has expired. Please log in again." : "The response was empty. Please retry.");
  });
}
