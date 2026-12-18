// Submit endpoint for the recipe book.
// Checks the passcode here (never in the public page), then files the link as a
// GitHub issue labelled "recipe-link". Opening that issue starts the recipe agent.
//
// Secrets (set with `wrangler secret put`): PASSCODE, GITHUB_TOKEN
// Vars (wrangler.toml): REPO, ALLOWED_ORIGIN

const HOSTS = ["tiktok.com", "tiktokv.com", "instagram.com", "facebook.com", "fb.watch", "fb.com",
               "youtube.com", "youtu.be", "pinterest.com", "pin.it"];

function cors(env) {
  return {
    "Access-Control-Allow-Origin": env.ALLOWED_ORIGIN || "*",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
  };
}

function reply(env, status, body) {
  return new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json", ...cors(env) },
  });
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") return new Response(null, { headers: cors(env) });
    if (request.method !== "POST") return reply(env, 405, { error: "POST only" });

    let data;
    try { data = await request.json(); } catch { return reply(env, 400, { error: "Bad request" }); }

    if ((data.passcode || "").trim() !== env.PASSCODE) {
      return reply(env, 401, { error: "Wrong passcode." });
    }

    let url;
    try { url = new URL((data.url || "").trim()); } catch { return reply(env, 400, { error: "That doesn't look like a link." }); }
    const host = url.hostname.toLowerCase();
    if (!HOSTS.some(h => host === h || host.endsWith("." + h))) {
      return reply(env, 400, { error: "Paste a TikTok, Instagram, Facebook or YouTube link." });
    }
    const who = String(data.added_by || "").slice(0, 40).replace(/[^\w .'-]/g, "");

    const res = await fetch(`https://api.github.com/repos/${env.REPO}/issues`, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${env.GITHUB_TOKEN}`,
        "Accept": "application/vnd.github+json",
        "User-Agent": "recipe-book-submit",
      },
      body: JSON.stringify({
        title: `Recipe link from ${who || "someone"}`,
        body: `${url.toString()}\n\nAdded by: ${who}`,
        labels: ["recipe-link"],
      }),
    });
    if (!res.ok) return reply(env, 502, { error: "Couldn't save the link. Try again in a minute." });
    return reply(env, 200, { ok: true });
  },
};
